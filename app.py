import os
import secrets
from datetime import datetime, date
from functools import wraps
from flask import Flask, render_template, request, redirect, url_for, flash, session, jsonify
from models import db, User, Course, Examination, Rubric, ExamSlot, Booking, Evaluation, EvaluationScore

app = Flask(__name__)
BASE_DIR = os.path.abspath(os.path.dirname(__file__))
ON_RENDER = os.environ.get('RENDER') == 'true' or bool(os.environ.get('RENDER_SERVICE_ID'))
secret_key = os.environ.get('SECRET_KEY')
if ON_RENDER and not secret_key:
    raise RuntimeError('Set SECRET_KEY in the Render Environment settings.')
app.config['SECRET_KEY'] = secret_key or secrets.token_hex(32)
app.config['SESSION_COOKIE_SECURE'] = ON_RENDER
db_path = os.path.abspath(os.environ.get('EMP_DB_PATH') or os.path.join(BASE_DIR, 'emp.db'))
os.makedirs(os.path.dirname(db_path), exist_ok=True)
app.config['SQLALCHEMY_DATABASE_URI'] = f"sqlite:///{db_path}"
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False

db.init_app(app)


# ---------------- HELPER DECORATORS ----------------
def login_required(role=None):
    def decorator(f):
        @wraps(f)
        def wrapper(*args, **kwargs):
            if 'user_id' not in session:
                flash('Please log in first.', 'warning')
                return redirect(url_for('login'))
            if role and session.get('role') != role:
                flash('You do not have permission to view that page.', 'danger')
                return redirect(url_for('index'))
            return f(*args, **kwargs)
        return wrapper
    return decorator


def get_current_user():
    if 'user_id' in session:
        return db.session.get(User, session['user_id'])
    return None


@app.context_processor
def inject_user():
    return dict(current_user=get_current_user())


# ---------------- PROGRAMMATIC DB SETUP ----------------
def init_db():
    with app.app_context():
        db.create_all()
        if not User.query.filter_by(role='Admin').first():
            admin = User(
                username='admin',
                email='admin@portal.local',
                role='Admin',
                status='Active',
                full_name='Administrator'
            )
            admin_password = os.environ.get('ADMIN_PASSWORD')
            if ON_RENDER and (not admin_password or len(admin_password) < 12):
                raise RuntimeError('Set ADMIN_PASSWORD (at least 12 characters) in Render Environment settings.')
            admin.set_password(admin_password or 'Admin@1233')
            db.session.add(admin)
            db.session.commit()


# ==================== AUTH ROUTES ====================
@app.route('/')
def index():
    role = session.get('role')
    if role == 'Admin':
        return redirect(url_for('admin_dashboard'))
    elif role == 'Examiner':
        return redirect(url_for('examiner_dashboard'))
    elif role == 'Student':
        return redirect(url_for('student_dashboard'))
    return redirect(url_for('login'))


@app.route('/login', methods=['GET', 'POST'])
def login():
    if 'user_id' in session:
        return redirect(url_for('index'))

    if request.method == 'POST':
        identifier = request.form.get('username', '').strip()
        password = request.form.get('password', '').strip()

        user = User.query.filter(
            (User.username == identifier) | (User.email == identifier)
        ).first()

        if not user or not user.check_password(password):
            flash('Invalid username or password.', 'danger')
            return render_template('login.html')

        if user.status == 'Pending':
            flash('Your examiner account is pending Admin approval.', 'warning')
            return render_template('login.html')

        if user.status == 'Deactivated':
            flash('Your account has been deactivated.', 'danger')
            return render_template('login.html')

        session['user_id'] = user.id
        session['username'] = user.username
        session['role'] = user.role
        flash(f'Welcome, {user.username}!', 'success')
        return redirect(url_for('index'))

    return render_template('login.html')


@app.route('/register', methods=['GET', 'POST'])
def register():
    if 'user_id' in session:
        return redirect(url_for('index'))

    if request.method == 'POST':
        role = request.form.get('role', 'Student')
        username = request.form.get('username', '').strip()
        email = request.form.get('email', '').strip().lower()
        password = request.form.get('password', '')
        confirm = request.form.get('confirm_password', '')

        if role not in ['Student', 'Examiner']:
            flash('Invalid role selected.', 'danger')
            return render_template('register.html')

        if not username or not email or not password:
            flash('All required fields must be filled.', 'warning')
            return render_template('register.html')

        if password != confirm:
            flash('Passwords do not match.', 'danger')
            return render_template('register.html')

        if User.query.filter((User.username == username) | (User.email == email)).first():
            flash('Username or email already exists.', 'danger')
            return render_template('register.html')

        user = User(
            username=username,
            email=email,
            role=role,
            status='Pending' if role == 'Examiner' else 'Active',
            full_name=request.form.get('full_name', '').strip() or username,
            department=request.form.get('department', '').strip(),
            contact_details=request.form.get('contact_details', '').strip()
        )
        user.set_password(password)
        db.session.add(user)
        db.session.commit()

        if role == 'Examiner':
            flash('Registered! Wait for Admin approval before logging in.', 'info')
        else:
            flash('Registration successful! You can now log in.', 'success')
        return redirect(url_for('login'))

    return render_template('register.html')


@app.route('/logout')
def logout():
    session.clear()
    flash('Logged out.', 'info')
    return redirect(url_for('login'))


# ==================== ADMIN ROUTES ====================
@app.route('/admin/dashboard')
@login_required('Admin')
def admin_dashboard():
    return render_template(
        'admin_dashboard.html',
        total_courses=Course.query.count(),
        total_exams=Examination.query.count(),
        total_examiners=User.query.filter_by(role='Examiner').count(),
        total_students=User.query.filter_by(role='Student').count(),
        total_slots=ExamSlot.query.count(),
        total_bookings=Booking.query.count(),
        pending_examiners_count=User.query.filter_by(role='Examiner', status='Pending').count(),
        recent_exams=Examination.query.order_by(Examination.created_at.desc()).limit(5).all(),
        recent_bookings=Booking.query.order_by(Booking.booking_date.desc()).limit(5).all()
    )


@app.route('/admin/courses', methods=['GET', 'POST'])
@login_required('Admin')
def admin_courses():
    if request.method == 'POST':
        code = request.form.get('course_code', '').strip().upper()
        name = request.form.get('course_name', '').strip()
        desc = request.form.get('description', '').strip()
        status = request.form.get('status', 'Active')

        if not code or not name:
            flash('Course code and name are required.', 'danger')
        elif Course.query.filter_by(course_code=code).first():
            flash(f'Course {code} already exists.', 'warning')
        else:
            db.session.add(Course(course_code=code, course_name=name, description=desc, status=status))
            db.session.commit()
            flash(f'Course {code} added.', 'success')
        return redirect(url_for('admin_courses'))

    courses = Course.query.order_by(Course.course_code.asc()).all()
    return render_template('admin_courses.html', courses=courses)


@app.route('/admin/courses/<int:id>/edit', methods=['POST'])
@login_required('Admin')
def admin_edit_course(id):
    course = Course.query.get_or_404(id)
    course.course_name = request.form.get('course_name', course.course_name).strip()
    course.description = request.form.get('description', '').strip()
    course.status = request.form.get('status', 'Active')
    db.session.commit()
    flash(f'Course {course.course_code} updated.', 'success')
    return redirect(url_for('admin_courses'))


@app.route('/admin/courses/<int:id>/delete', methods=['POST'])
@login_required('Admin')
def admin_delete_course(id):
    course = Course.query.get_or_404(id)
    db.session.delete(course)
    db.session.commit()
    flash('Course deleted.', 'info')
    return redirect(url_for('admin_courses'))


@app.route('/admin/examinations', methods=['GET', 'POST'])
@login_required('Admin')
def admin_examinations():
    if request.method == 'POST':
        course_id = request.form.get('course_id', type=int)
        exam_name = request.form.get('exam_name', '').strip()
        exam_type = request.form.get('exam_type', 'Viva')
        duration = request.form.get('duration', type=int) or 30
        max_marks = request.form.get('max_marks', type=float) or 100.0
        sc_start = request.form.get('slot_creation_start')
        sc_end = request.form.get('slot_creation_end')
        sb_start = request.form.get('slot_booking_start')
        sb_end = request.form.get('slot_booking_end')
        status = request.form.get('status', 'Draft')

        if not (course_id and exam_name and sc_start and sc_end and sb_start and sb_end):
            flash('Please fill all required examination fields.', 'danger')
            return redirect(url_for('admin_examinations'))

        exam = Examination(
            course_id=course_id,
            exam_name=exam_name,
            exam_type=exam_type,
            duration=duration,
            max_marks=max_marks,
            slot_creation_start_date=datetime.strptime(sc_start, '%Y-%m-%d').date(),
            slot_creation_end_date=datetime.strptime(sc_end, '%Y-%m-%d').date(),
            slot_booking_start_date=datetime.strptime(sb_start, '%Y-%m-%d').date(),
            slot_booking_end_date=datetime.strptime(sb_end, '%Y-%m-%d').date(),
            status=status
        )
        db.session.add(exam)
        db.session.commit()
        flash('Examination created.', 'success')
        return redirect(url_for('admin_exam_detail', id=exam.id))

    course_filter = request.args.get('course_id')
    status_filter = request.args.get('status')
    query = Examination.query
    if course_filter:
        query = query.filter_by(course_id=course_filter)
    if status_filter:
        query = query.filter_by(status=status_filter)

    return render_template(
        'admin_examinations.html',
        exams=query.order_by(Examination.created_at.desc()).all(),
        courses=Course.query.filter_by(status='Active').all(),
        selected_course=course_filter,
        selected_status=status_filter
    )


@app.route('/admin/examinations/<int:id>', methods=['GET', 'POST'])
@login_required('Admin')
def admin_exam_detail(id):
    exam = Examination.query.get_or_404(id)
    if request.method == 'POST':
        action = request.form.get('action')
        if action == 'update_status':
            exam.status = request.form.get('status', exam.status)
            db.session.commit()
            flash(f'Status updated to {exam.status}.', 'info')
        elif action == 'add_rubric':
            name = request.form.get('criterion_name', '').strip()
            marks = request.form.get('maximum_marks', type=float)
            weightage = request.form.get('weightage', type=float) or 1.0
            desc = request.form.get('description', '').strip()
            if name and marks and marks > 0:
                db.session.add(Rubric(examination_id=exam.id, criterion_name=name, maximum_marks=marks, weightage=weightage, description=desc))
                db.session.commit()
                flash('Rubric added.', 'success')
        elif action == 'delete_exam':
            db.session.delete(exam)
            db.session.commit()
            flash('Examination deleted.', 'info')
            return redirect(url_for('admin_examinations'))
        return redirect(url_for('admin_exam_detail', id=id))

    rubrics = Rubric.query.filter_by(examination_id=id).all()
    slots = ExamSlot.query.filter_by(examination_id=id).order_by(ExamSlot.date.asc()).all()
    return render_template('admin_exam_detail.html', exam=exam, rubrics=rubrics, slots=slots, total_rubric_marks=sum(r.maximum_marks for r in rubrics))


@app.route('/admin/rubrics/<int:id>/delete', methods=['POST'])
@login_required('Admin')
def admin_delete_rubric(id):
    rubric = Rubric.query.get_or_404(id)
    exam_id = rubric.examination_id
    db.session.delete(rubric)
    db.session.commit()
    flash('Rubric removed.', 'info')
    return redirect(url_for('admin_exam_detail', id=exam_id))


@app.route('/admin/examiners', methods=['GET', 'POST'])
@login_required('Admin')
def admin_examiners():
    if request.method == 'POST':
        username = request.form.get('username', '').strip()
        email = request.form.get('email', '').strip().lower()
        password = request.form.get('password', '').strip()
        full_name = request.form.get('full_name', '').strip() or username
        department = request.form.get('department', '').strip()
        contact = request.form.get('contact_details', '').strip()

        if not username or not email or len(password) < 6:
            flash('Username, email, and a password (min 6 chars) are required.', 'danger')
        elif User.query.filter((User.username == username) | (User.email == email)).first():
            flash('Username or email already exists.', 'warning')
        else:
            prof = User(
                username=username, email=email, role='Examiner', status='Active',
                full_name=full_name, department=department, contact_details=contact
            )
            prof.set_password(password)
            db.session.add(prof)
            db.session.commit()
            flash(f'Examiner "{username}" created and activated.', 'success')
        return redirect(url_for('admin_examiners'))

    return render_template(
        'admin_examiners.html',
        pending_examiners=User.query.filter_by(role='Examiner', status='Pending').all(),
        active_examiners=User.query.filter_by(role='Examiner', status='Active').all(),
        deactivated_examiners=User.query.filter_by(role='Examiner', status='Deactivated').all()
    )


@app.route('/admin/examiners/<int:id>/approve', methods=['POST'])
@login_required('Admin')
def admin_approve_examiner(id):
    user = User.query.get_or_404(id)
    user.status = 'Active'
    db.session.commit()
    flash(f'Examiner "{user.username}" approved.', 'success')
    return redirect(url_for('admin_examiners'))


@app.route('/admin/examiners/<int:id>/toggle', methods=['POST'])
@login_required('Admin')
def admin_toggle_examiner(id):
    user = User.query.get_or_404(id)
    user.status = 'Deactivated' if user.status == 'Active' else 'Active'
    db.session.commit()
    flash(f'Examiner "{user.username}" status changed to {user.status}.', 'info')
    return redirect(url_for('admin_examiners'))


@app.route('/admin/slots', methods=['GET', 'POST'])
@login_required('Admin')
def admin_slots():
    if request.method == 'POST':
        slot_id = request.form.get('slot_id', type=int)
        examiner_id = request.form.get('examiner_id', type=int)
        slot = ExamSlot.query.get_or_404(slot_id)
        slot.examiner_id = examiner_id
        db.session.commit()
        flash(f'Slot #{slot.id} examiner updated.', 'success')
        return redirect(url_for('admin_slots'))

    return render_template(
        'admin_slots.html',
        slots=ExamSlot.query.order_by(ExamSlot.date.desc()).all(),
        active_examiners=User.query.filter_by(role='Examiner', status='Active').all()
    )


@app.route('/admin/bookings', methods=['GET', 'POST'])
@login_required('Admin')
def admin_bookings():
    if request.method == 'POST':
        booking_id = request.form.get('booking_id', type=int)
        new_slot_id = request.form.get('new_slot_id', type=int)
        booking = Booking.query.get_or_404(booking_id)
        new_slot = ExamSlot.query.get_or_404(new_slot_id)

        if new_slot.available_seats > 0:
            old_slot = booking.slot
            booking.slot_id = new_slot.id
            booking.status = 'Booked'
            db.session.flush()
            old_slot.update_availability()
            new_slot.update_availability()
            db.session.commit()
            flash(f'Booking #{booking.id} rescheduled.', 'success')
        else:
            flash('Selected slot is full.', 'danger')
        return redirect(url_for('admin_bookings'))

    return render_template(
        'admin_bookings.html',
        bookings=Booking.query.order_by(Booking.booking_date.desc()).all(),
        available_slots=ExamSlot.query.filter(ExamSlot.available_seats > 0, ExamSlot.status == 'Available').all()
    )


@app.route('/admin/search')
@login_required('Admin')
def admin_search():
    q = request.args.get('q', '').strip()
    students = User.query.filter(User.role == 'Student', User.username.ilike(f'%{q}%')).all() if q else []
    examiners = User.query.filter(User.role == 'Examiner', User.username.ilike(f'%{q}%')).all() if q else []
    exams = Examination.query.filter(Examination.exam_name.ilike(f'%{q}%')).all() if q else []
    bookings = [Booking.query.get(int(q))] if q.isdigit() and Booking.query.get(int(q)) else []
    return render_template('admin_search.html', query=q, students=students, examiners=examiners, exams=exams, bookings=bookings)


# ==================== EXAMINER ROUTES ====================
@app.route('/examiner/dashboard')
@login_required('Examiner')
def examiner_dashboard():
    today = date.today()
    my_slots = ExamSlot.query.filter_by(examiner_id=session['user_id']).order_by(ExamSlot.date.asc()).all()
    slot_ids = [s.id for s in my_slots]
    active_bookings = Booking.query.filter(Booking.slot_id.in_(slot_ids), Booking.status.in_(['Booked', 'Completed'])).all() if slot_ids else []
    pending_evals = [b for b in active_bookings if not b.evaluation]
    open_exams = Examination.query.filter(
        Examination.status.in_(['Draft', 'Slot Creation', 'Booking Open']),
        Examination.slot_creation_start_date <= today,
        Examination.slot_creation_end_date >= today
    ).all()

    return render_template(
        'examiner_dashboard.html',
        total_slots=len(my_slots),
        total_booked_students=len(active_bookings),
        pending_evaluations=pending_evals,
        open_exams=open_exams
    )


@app.route('/examiner/slots', methods=['GET', 'POST'])
@login_required('Examiner')
def examiner_slots():
    today = date.today()
    if request.method == 'POST':
        exam_id = request.form.get('examination_id', type=int)
        exam = Examination.query.get_or_404(exam_id)
        if not (exam.slot_creation_start_date <= today <= exam.slot_creation_end_date):
            flash('Slot creation window is closed for this exam.', 'danger')
            return redirect(url_for('examiner_slots'))

        slot_date = datetime.strptime(request.form.get('date'), '%Y-%m-%d').date()
        start_t = datetime.strptime(request.form.get('start_time'), '%H:%M').time()
        end_t = datetime.strptime(request.form.get('end_time'), '%H:%M').time()
        cap = request.form.get('capacity', type=int) or 1

        if start_t >= end_t or cap < 1:
            flash('Invalid time range or capacity.', 'danger')
        else:
            slot = ExamSlot(
                examination_id=exam.id, examiner_id=session['user_id'],
                date=slot_date, start_time=start_t, end_time=end_t,
                maximum_student_capacity=cap, available_seats=cap, status='Available'
            )
            db.session.add(slot)
            db.session.commit()
            flash('Slot created.', 'success')
        return redirect(url_for('examiner_slots'))

    my_slots = ExamSlot.query.filter_by(examiner_id=session['user_id']).order_by(ExamSlot.date.desc()).all()
    available_exams = Examination.query.filter(
        Examination.status.in_(['Draft', 'Slot Creation', 'Booking Open']),
        Examination.slot_creation_start_date <= today,
        Examination.slot_creation_end_date >= today
    ).all()
    return render_template('examiner_slots.html', my_slots=my_slots, available_exams=available_exams)


@app.route('/examiner/slots/<int:id>/delete', methods=['POST'])
@login_required('Examiner')
def examiner_delete_slot(id):
    slot = ExamSlot.query.get_or_404(id)
    if slot.examiner_id == session['user_id'] and Booking.query.filter_by(slot_id=slot.id, status='Booked').count() == 0:
        db.session.delete(slot)
        db.session.commit()
        flash('Slot deleted.', 'info')
    else:
        flash('Cannot delete slot with active bookings.', 'danger')
    return redirect(url_for('examiner_slots'))


@app.route('/examiner/slots/<int:id>/students')
@login_required('Examiner')
def examiner_slot_students(id):
    slot = ExamSlot.query.get_or_404(id)
    if slot.examiner_id != session['user_id']:
        flash('Unauthorized.', 'danger')
        return redirect(url_for('examiner_slots'))
    bookings = Booking.query.filter_by(slot_id=slot.id).order_by(Booking.booking_date.asc()).all()
    return render_template('examiner_slot_students.html', slot=slot, bookings=bookings)


@app.route('/examiner/evaluate/<int:booking_id>', methods=['GET', 'POST'])
@login_required('Examiner')
def examiner_evaluate(booking_id):
    booking = Booking.query.get_or_404(booking_id)
    if booking.slot.examiner_id != session['user_id']:
        flash('You can only evaluate students booked in your own slots.', 'danger')
        return redirect(url_for('examiner_dashboard'))

    rubrics = Rubric.query.filter_by(examination_id=booking.slot.examination_id).all()
    evaluation = booking.evaluation

    if request.method == 'POST':
        remarks = request.form.get('remarks', '').strip()
        total = 0.0
        scores = []
        for r in rubrics:
            val = request.form.get(f'rubric_{r.id}', type=float)
            if val is None or val < 0 or val > r.maximum_marks:
                flash(f'Invalid marks for {r.criterion_name}.', 'danger')
                return render_template('examiner_evaluate.html', booking=booking, rubrics=rubrics, evaluation=evaluation)
            scores.append((r.id, val))
            total += val

        if not evaluation:
            evaluation = Evaluation(booking_id=booking.id, examiner_id=session['user_id'], total_marks=total, remarks=remarks)
            db.session.add(evaluation)
            db.session.flush()
        else:
            evaluation.total_marks = total
            evaluation.remarks = remarks
            EvaluationScore.query.filter_by(evaluation_id=evaluation.id).delete()

        for rid, val in scores:
            db.session.add(EvaluationScore(evaluation_id=evaluation.id, rubric_id=rid, marks_awarded=val))

        booking.status = 'Completed'
        db.session.commit()
        flash('Evaluation saved!', 'success')
        return redirect(url_for('examiner_slot_students', id=booking.slot_id))

    return render_template('examiner_evaluate.html', booking=booking, rubrics=rubrics, evaluation=evaluation)


# ==================== STUDENT ROUTES ====================
@app.route('/student/dashboard')
@login_required('Student')
def student_dashboard():
    today = date.today()
    my_bookings = Booking.query.filter_by(student_id=session['user_id'], status='Booked').all()
    available_exams = Examination.query.filter(
        Examination.status == 'Booking Open',
        Examination.slot_booking_start_date <= today,
        Examination.slot_booking_end_date >= today
    ).all()
    my_evals = Evaluation.query.join(Booking).filter(Booking.student_id == session['user_id']).all()
    return render_template('student_dashboard.html', my_active_bookings=my_bookings, available_exams=available_exams, my_evaluations=my_evals)


@app.route('/student/exams')
@login_required('Student')
def student_exams():
    today = date.today()
    q = request.args.get('q', '').strip()
    course_id = request.args.get('course_id')
    query = Examination.query.filter(
        Examination.status == 'Booking Open',
        Examination.slot_booking_start_date <= today,
        Examination.slot_booking_end_date >= today
    )
    if q:
        query = query.filter(Examination.exam_name.ilike(f'%{q}%'))
    if course_id:
        query = query.filter_by(course_id=course_id)

    booked_exam_ids = [b.slot.examination_id for b in Booking.query.filter_by(student_id=session['user_id'], status='Booked').all()]
    return render_template(
        'student_exams.html',
        available_exams=query.all(),
        courses=Course.query.filter_by(status='Active').all(),
        booked_exam_ids=booked_exam_ids,
        query_text=q,
        selected_course=course_id
    )


@app.route('/student/exams/<int:id>/slots')
@login_required('Student')
def student_exam_slots(id):
    exam = Examination.query.get_or_404(id)
    today = date.today()
    existing = Booking.query.join(ExamSlot).filter(
        ExamSlot.examination_id == exam.id,
        Booking.student_id == session['user_id'],
        Booking.status == 'Booked'
    ).first()
    slots = ExamSlot.query.filter(
        ExamSlot.examination_id == exam.id,
        ExamSlot.date >= today,
        ExamSlot.status.in_(['Available', 'Full'])
    ).order_by(ExamSlot.date.asc(), ExamSlot.start_time.asc()).all()
    return render_template('student_slots.html', exam=exam, slots=slots, existing_booking=existing)


@app.route('/student/book/<int:slot_id>', methods=['POST'])
@login_required('Student')
def student_book_slot(slot_id):
    slot = ExamSlot.query.get_or_404(slot_id)
    exam = slot.examination
    today = date.today()

    if not (exam.status == 'Booking Open' and exam.slot_booking_start_date <= today <= exam.slot_booking_end_date):
        flash('Booking window is closed.', 'danger')
        return redirect(url_for('student_exams'))

    dup = Booking.query.join(ExamSlot).filter(
        ExamSlot.examination_id == exam.id,
        Booking.student_id == session['user_id'],
        Booking.status == 'Booked'
    ).first()
    if dup:
        flash('Duplicate bookings for the same examination are not allowed.', 'warning')
        return redirect(url_for('student_bookings'))

    if slot.available_seats <= 0 or slot.status != 'Available':
        flash('This slot is already full.', 'danger')
        return redirect(url_for('student_exam_slots', id=exam.id))

    db.session.add(Booking(student_id=session['user_id'], slot_id=slot.id, status='Booked'))
    db.session.flush()
    slot.update_availability()
    db.session.commit()
    flash('Slot booked successfully!', 'success')
    return redirect(url_for('student_bookings'))


@app.route('/student/bookings')
@login_required('Student')
def student_bookings():
    bookings = Booking.query.filter_by(student_id=session['user_id']).order_by(Booking.booking_date.desc()).all()
    return render_template('student_bookings.html', bookings=bookings, today=date.today())


@app.route('/student/bookings/<int:id>/cancel', methods=['POST'])
@login_required('Student')
def student_cancel_booking(id):
    booking = Booking.query.get_or_404(id)
    if booking.student_id != session['user_id']:
        flash('Unauthorized.', 'danger')
        return redirect(url_for('student_bookings'))

    if date.today() > booking.slot.examination.slot_booking_end_date:
        flash('Booking deadline has passed; cannot cancel.', 'danger')
        return redirect(url_for('student_bookings'))

    slot = booking.slot
    booking.status = 'Cancelled'
    db.session.flush()
    slot.update_availability()
    db.session.commit()
    flash('Booking cancelled.', 'info')
    return redirect(url_for('student_bookings'))


@app.route('/student/results')
@login_required('Student')
def student_results():
    evals = Evaluation.query.join(Booking).filter(Booking.student_id == session['user_id']).order_by(Evaluation.evaluated_at.desc()).all()
    return render_template('student_results.html', evaluations=evals)


@app.route('/student/results/<int:id>')
@login_required('Student')
def student_scorecard(id):
    evaluation = Evaluation.query.get_or_404(id)
    if evaluation.booking.student_id != session['user_id']:
        flash('Access denied.', 'danger')
        return redirect(url_for('student_results'))
    return render_template('student_scorecard.html', evaluation=evaluation)


@app.route('/student/profile', methods=['GET', 'POST'])
@login_required('Student')
def student_profile():
    user = get_current_user()
    if request.method == 'POST':
        email = request.form.get('email', '').strip().lower()
        pw = request.form.get('password', '')
        if email:
            user.email = email
        if pw and len(pw) >= 6:
            user.set_password(pw)
        db.session.commit()
        flash('Profile updated.', 'success')
        return redirect(url_for('student_profile'))
    return render_template('student_profile.html')


# ==================== SIMPLE JSON API ====================
@app.route('/api/stats')
def api_stats():
    return jsonify({
        'courses': Course.query.count(),
        'examinations': Examination.query.count(),
        'slots': ExamSlot.query.count(),
        'bookings': Booking.query.count()
    })


@app.route('/api/examinations')
def api_examinations():
    exams = Examination.query.all()
    return jsonify([{
        'id': e.id, 'name': e.exam_name, 'course': e.course.course_code,
        'type': e.exam_type, 'status': e.status
    } for e in exams])


if __name__ == '__main__':
    init_db()
    app.run(host='0.0.0.0', port=int(os.environ.get('PORT', '5000')),
            debug=False, use_reloader=False)
