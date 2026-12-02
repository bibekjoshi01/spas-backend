"""Synthetic QA data builders. Importing this module performs no I/O."""


def seed_reporting_volume(batch, semester, allocation, actor):
    """Synthetic reporting volume, isolated from the two-student teaching journey."""
    from datetime import date, timedelta

    from django.contrib.auth.hashers import make_password

    from src.performance.models import AttendanceRecord, AttendanceSession
    from src.students.models import SemesterEnrollment, Student, SubjectEnrollment
    from src.user.models import User

    users = User.objects.bulk_create(
        [
            User(
                username=f"load-student-{index}",
                email=f"load-{index}@example.test",
                password=make_password(None),
                first_name="Load",
                last_name=f"Student{index}",
                full_name=f"Load Student{index}",
                must_change_password=True,
            )
            for index in range(500)
        ]
    )
    students = Student.objects.bulk_create(
        [
            Student(
                user=user,
                batch=batch,
                roll_number=f"LOAD-{index:04d}",
                first_name="Load",
                last_name=f"Student{index}",
                created_by=actor,
            )
            for index, user in enumerate(users)
        ]
    )
    SemesterEnrollment.objects.bulk_create(
        [
            SemesterEnrollment(student=student, batch_semester=semester, created_by=actor)
            for student in students
        ]
    )
    enrollments = SubjectEnrollment.objects.bulk_create(
        [
            SubjectEnrollment(student=student, allocation_id=allocation, created_by=actor)
            for student in students
        ]
    )
    dates = []
    day = date(2026, 1, 1)
    while len(dates) < 50:
        if day.weekday() < 5:
            dates.append(day)
        day += timedelta(days=1)
    sessions = AttendanceSession.objects.bulk_create(
        [AttendanceSession(allocation_id=allocation, date=day, created_by=actor) for day in dates]
    )
    AttendanceRecord.objects.bulk_create(
        [
            AttendanceRecord(
                session=session,
                enrollment=enrollment,
                status="ABSENT" if (i + j) % 10 == 0 else "PRESENT",
                created_by=actor,
            )
            for i, enrollment in enumerate(enrollments)
            for j, session in enumerate(sessions)
        ],
        batch_size=1000,
    )
