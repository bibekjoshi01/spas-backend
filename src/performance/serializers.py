import json
from collections.abc import Mapping
from pathlib import Path

from django.core.validators import FileExtensionValidator
from django.db import transaction
from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied
from rest_framework.generics import get_object_or_404

# Project Imports
from src.academics.constants import SemesterStatus
from src.academics.models import SubjectAllocation
from src.academics.serializers import AuditedModelSerializer, created, updated
from src.academics.teaching_calendar import TeachingCalendar
from src.libs.get_context import get_user_by_context
from src.libs.permissions import get_permissions_for_user, scope_to_allocation_owner
from src.students.models import SubjectEnrollment

from .assignment_content import (
    ATTACHMENT_EXTENSIONS,
    MAX_ASSIGNMENT_ATTACHMENTS,
    MAX_ATTACHMENT_BYTES,
    validate_assignment_description,
)
from .constants import AssignmentStatus, AttendanceStatus
from .models import (
    Assignment,
    AssignmentAttachment,
    AssignmentSubmission,
    AttendanceRecord,
    AttendanceSession,
    ClassPerformanceRating,
    InternalExam,
    InternalExamMark,
    PerformanceWeightConfiguration,
)


class PerformanceWeightConfigurationSerializer(serializers.ModelSerializer):
    # Declared rather than inferred so an out-of-range figure comes back as a
    # field error instead of a database integrity error from the constraint.
    attendance_eligibility_threshold = serializers.DecimalField(
        max_digits=5,
        decimal_places=2,
        min_value=0,
        max_value=100,
        required=False,
    )

    class Meta:
        model = PerformanceWeightConfiguration
        fields = (
            "attendance_weight",
            "class_performance_weight",
            "assignment_weight",
            "assessment_weight",
            "attendance_eligibility_threshold",
            "updated_at",
        )
        read_only_fields = ("updated_at",)

    def validate(self, attrs):
        instance = self.instance
        values = {
            field: attrs.get(field, getattr(instance, field, None))
            for field in (
                "attendance_weight",
                "class_performance_weight",
                "assignment_weight",
                "assessment_weight",
            )
        }
        if any(value is None for value in values.values()):
            raise serializers.ValidationError("All four performance weights are required.")
        if sum(values.values()) != 100:
            raise serializers.ValidationError("Performance weights must total exactly 100%.")
        return attrs


class RosterEntryReadSerializer(serializers.ModelSerializer):
    enrollment = serializers.IntegerField(source="id", read_only=True)
    roll_number = serializers.CharField(source="student.roll_number", read_only=True)
    full_name = serializers.CharField(source="student.full_name", read_only=True)
    phone_no = serializers.CharField(source="student.phone_no", read_only=True)

    class Meta:
        model = SubjectEnrollment
        fields = (
            "enrollment",
            "student_id",
            "roll_number",
            "full_name",
            "phone_no",
            "is_retake",
        )


class RoundedFloatField(serializers.FloatField):
    """
    Trims a database-computed ratio to two decimal places.

    The percentage is divided in SQL so the filter and ordering keep full
    precision; only the figure handed to the reader is rounded, which stops
    one class in six from being reported as 16.666666666666668 percent.
    """

    def to_representation(self, value) -> float:
        return round(float(super().to_representation(value)), 2)


class AttendanceAttentionSerializer(serializers.ModelSerializer):
    enrollment = serializers.IntegerField(source="id", read_only=True)
    full_name = serializers.CharField(source="student.full_name", read_only=True)
    roll_number = serializers.CharField(source="student.roll_number", read_only=True)
    email = serializers.CharField(source="student.email", read_only=True)
    phone_no = serializers.CharField(source="student.phone_no", read_only=True)
    alternate_phone_no = serializers.CharField(source="student.alternate_phone_no", read_only=True)
    allocation = serializers.IntegerField(source="allocation_id", read_only=True)
    subject_code = serializers.CharField(source="allocation.subject.code", read_only=True)
    subject_name = serializers.CharField(source="allocation.subject.name", read_only=True)
    program_code = serializers.CharField(source="allocation.subject.program.code", read_only=True)
    batch_year = serializers.IntegerField(
        source="allocation.batch_semester.batch.year", read_only=True
    )
    semester = serializers.IntegerField(source="allocation.batch_semester.semester", read_only=True)
    teacher_name = serializers.CharField(source="allocation.teacher.full_name", read_only=True)
    classes_held = serializers.IntegerField(read_only=True)
    present_count = serializers.IntegerField(read_only=True)
    absent_count = serializers.IntegerField(read_only=True)
    late_count = serializers.IntegerField(read_only=True)
    excused_count = serializers.IntegerField(read_only=True)
    attendance_percentage = RoundedFloatField(read_only=True)
    last_attendance_date = serializers.DateField(read_only=True, allow_null=True)

    class Meta:
        model = SubjectEnrollment
        fields = (
            "enrollment",
            "student_id",
            "full_name",
            "roll_number",
            "email",
            "phone_no",
            "alternate_phone_no",
            "allocation",
            "subject_code",
            "subject_name",
            "program_code",
            "batch_year",
            "semester",
            "teacher_name",
            "classes_held",
            "present_count",
            "absent_count",
            "late_count",
            "excused_count",
            "attendance_percentage",
            "last_attendance_date",
        )


class OwnAllocationMixin:
    """
    Refuses to write against a class the caller was not allocated.

    Holding add_attendance says a teacher may record attendance; it does not
    say whose class. Without this, any teacher could post marks onto another
    teacher's roster.
    """

    def validate_allocation(self, allocation):
        user = get_user_by_context(self.context)

        allowed = scope_to_allocation_owner(
            SubjectAllocation.objects.filter(pk=allocation.pk),
            user,
            path="teacher",
        ).exists()

        if not allowed:
            raise serializers.ValidationError("That class is not allocated to you.")

        validate_allocation_is_writable(allocation)

        return allocation


def validate_allocation_is_writable(allocation: SubjectAllocation) -> None:
    """Performance records are immutable outside a running semester."""
    status = allocation.batch_semester.status
    if status == SemesterStatus.COMPLETED.value:
        raise serializers.ValidationError(
            "This semester is completed. Historical class records are read-only."
        )
    if status == SemesterStatus.UPCOMING.value:
        raise serializers.ValidationError(
            "This semester has not started. Class records are read-only."
        )


class RosterEntryMixin:
    """
    Shared validation for anything written a roster at a time.

    Every entry names a SubjectEnrollment. Each one is checked against the
    parent's allocation, which is the guarantee that a mark can never land on a
    student who is not taking the subject.
    """

    def resolve_enrollments(self, allocation: SubjectAllocation, entries: list[dict]) -> dict:
        enrollment_ids = [entry["enrollment"] for entry in entries]

        if len(set(enrollment_ids)) != len(enrollment_ids):
            raise serializers.ValidationError(
                {"entries": "The same student appears more than once."}
            )

        found = SubjectEnrollment.objects.filter(
            id__in=enrollment_ids, allocation=allocation, is_archived=False
        )
        by_id = {enrollment.id: enrollment for enrollment in found}

        missing = sorted(set(enrollment_ids) - set(by_id))
        if missing:
            raise serializers.ValidationError(
                {"entries": f"These students are not registered on this class: {missing}."}
            )

        return by_id


# Attendance
# ------------------------------------------------------------------------------------


class AttendanceEntrySerializer(serializers.Serializer):
    enrollment = serializers.IntegerField()
    status = serializers.ChoiceField(choices=AttendanceStatus.choices())
    excuse_reason = serializers.CharField(
        required=False, allow_blank=True, default="", max_length=500
    )

    def validate(self, attrs):
        if attrs["status"] != AttendanceStatus.EXCUSED.value and attrs["excuse_reason"]:
            raise serializers.ValidationError(
                {"excuse_reason": ("An excuse reason can only be recorded for excused attendance.")}
            )
        return attrs


class AttendanceRecordReadSerializer(serializers.ModelSerializer):
    student_id = serializers.IntegerField(source="enrollment.student_id", read_only=True)
    roll_number = serializers.CharField(source="enrollment.student.roll_number", read_only=True)
    full_name = serializers.CharField(source="enrollment.student.full_name", read_only=True)
    phone_no = serializers.CharField(source="enrollment.student.phone_no", read_only=True)

    class Meta:
        model = AttendanceRecord
        fields = (
            "id",
            "enrollment",
            "student_id",
            "roll_number",
            "full_name",
            "phone_no",
            "status",
            "excuse_reason",
        )


class AttendanceSessionListSerializer(serializers.ModelSerializer):
    subject_code = serializers.CharField(source="allocation.subject.code", read_only=True)
    present_count = serializers.IntegerField(read_only=True)
    marked_count = serializers.IntegerField(read_only=True)

    class Meta:
        model = AttendanceSession
        fields = (
            "id",
            "uuid",
            "allocation",
            "subject_code",
            "date",
            "period",
            "makeup_reason",
            "marked_count",
            "present_count",
        )


class AttendanceSessionRetrieveSerializer(serializers.ModelSerializer):
    records = AttendanceRecordReadSerializer(many=True, read_only=True)

    class Meta:
        model = AttendanceSession
        fields = ("id", "uuid", "allocation", "date", "period", "makeup_reason", "records")


class AttendanceSessionCreateSerializer(
    OwnAllocationMixin, RosterEntryMixin, serializers.Serializer
):
    """
    Record one class and the whole roster's attendance in a single call.

    The teacher's screen submits once; re-submitting the same date updates the
    marks rather than creating a second session.
    """

    allocation = serializers.PrimaryKeyRelatedField(
        queryset=SubjectAllocation.objects.filter(is_archived=False)
    )
    date = serializers.DateField()
    period = serializers.IntegerField(default=1, min_value=1)
    makeup_reason = serializers.CharField(required=False, allow_blank=True, max_length=500)
    entries = AttendanceEntrySerializer(many=True, allow_empty=False)

    def validate_date(self, value):
        if value > timezone.localdate():
            raise serializers.ValidationError("A class cannot be recorded for a future date.")
        return value

    def validate(self, attrs):
        attrs = super().validate(attrs)
        allocation = attrs["allocation"]
        validate_allocation_is_writable(allocation)
        user = get_user_by_context(self.context)
        existing = AttendanceSession.objects.filter(
            allocation=allocation,
            date=attrs["date"],
            period=attrs["period"],
            is_archived=False,
        ).exists()
        required_permission = "edit_attendance" if existing else "add_attendance"
        if not user.is_superuser and required_permission not in get_permissions_for_user(user):
            raise PermissionDenied("You do not have permission to change this attendance session.")

        semester = allocation.batch_semester
        date = attrs["date"]

        if semester.start_date and date < semester.start_date:
            raise serializers.ValidationError(
                {"date": "Attendance cannot be recorded before the semester starts."}
            )
        if semester.end_date and date > semester.end_date:
            raise serializers.ValidationError(
                {"date": "Attendance cannot be recorded after the semester ends."}
            )
        error = TeachingCalendar(date, date).attendance_error(date)
        if error:
            raise serializers.ValidationError({"date": error})
        return attrs

    @transaction.atomic
    def create(self, validated_data):
        user = get_user_by_context(self.context)
        allocation = validated_data["allocation"]
        # Serialize concurrent attendance writes for the same class.
        SubjectAllocation.objects.select_for_update().get(pk=allocation.pk)
        entries = validated_data["entries"]
        by_id = self.resolve_enrollments(allocation, entries)

        session, created_session = AttendanceSession.objects.get_or_create(
            allocation=allocation,
            date=validated_data["date"],
            period=validated_data["period"],
            is_archived=False,
            defaults={"created_by": user, "makeup_reason": validated_data.get("makeup_reason", "")},
        )
        if not created_session:
            session.updated_by = user
            if "makeup_reason" in validated_data:
                session.makeup_reason = validated_data["makeup_reason"]
            session.save(update_fields=("updated_by", "updated_at", "makeup_reason"))

        for entry in entries:
            AttendanceRecord.objects.update_or_create(
                session=session,
                enrollment=by_id[entry["enrollment"]],
                is_archived=False,
                defaults={
                    "status": entry["status"],
                    "excuse_reason": entry["excuse_reason"],
                    "updated_by": user,
                },
                create_defaults={
                    "status": entry["status"],
                    "excuse_reason": entry["excuse_reason"],
                    "created_by": user,
                },
            )

        return session

    def to_representation(self, instance):
        return {
            "message": "Attendance recorded successfully.",
            "id": instance.id,
            "marked": instance.records.filter(is_archived=False).count(),
        }


# Internal exams
# ------------------------------------------------------------------------------------


class InternalExamListSerializer(serializers.ModelSerializer):
    subject_code = serializers.CharField(source="allocation.subject.code", read_only=True)
    marked_count = serializers.IntegerField(read_only=True)
    absent_count = serializers.IntegerField(read_only=True)
    passed_count = serializers.IntegerField(read_only=True)
    average_marks = serializers.DecimalField(
        max_digits=7, decimal_places=2, read_only=True, allow_null=True
    )

    class Meta:
        model = InternalExam
        fields = (
            "id",
            "uuid",
            "allocation",
            "subject_code",
            "title",
            "exam_type",
            "full_marks",
            "pass_marks",
            "exam_date",
            "marked_count",
            "absent_count",
            "passed_count",
            "average_marks",
            "is_active",
        )


class InternalExamCreateSerializer(OwnAllocationMixin, AuditedModelSerializer):
    pass_marks = serializers.IntegerField(min_value=1, required=True)

    class Meta:
        model = InternalExam
        fields = ("allocation", "title", "exam_type", "full_marks", "pass_marks", "exam_date")

    to_representation = created("Exam")


class InternalExamPatchSerializer(AuditedModelSerializer):
    pass_marks = serializers.IntegerField(min_value=1, required=False)

    class Meta:
        model = InternalExam
        fields = ("title", "exam_type", "full_marks", "pass_marks", "exam_date", "is_active")

    def validate(self, attrs):
        validate_allocation_is_writable(self.instance.allocation)
        return super().validate(attrs)

    @transaction.atomic
    def update(self, instance, validated_data):
        # Grade writes acquire the same lock before checking the current scale.
        instance = get_object_or_404(
            InternalExam.objects.select_for_update(), pk=instance.pk, is_archived=False
        )
        validate_allocation_is_writable(instance.allocation)
        return super().update(instance, validated_data)

    to_representation = updated("Exam")


class InternalExamMarkReadSerializer(serializers.ModelSerializer):
    roll_number = serializers.CharField(source="enrollment.student.roll_number", read_only=True)
    full_name = serializers.CharField(source="enrollment.student.full_name", read_only=True)

    class Meta:
        model = InternalExamMark
        fields = ("id", "enrollment", "roll_number", "full_name", "marks_obtained", "is_absent")


class InternalExamMarkEntrySerializer(serializers.Serializer):
    enrollment = serializers.IntegerField()
    marks_obtained = serializers.DecimalField(
        max_digits=5, decimal_places=2, required=False, allow_null=True
    )
    is_absent = serializers.BooleanField(default=False)


class InternalExamMarkBulkSerializer(RosterEntryMixin, serializers.Serializer):
    """Enter or correct a whole exam's marks in one call."""

    entries = InternalExamMarkEntrySerializer(many=True, allow_empty=False)

    def validate(self, attrs):
        exam: InternalExam = self.context["exam"]
        validate_allocation_is_writable(exam.allocation)

        for entry in attrs["entries"]:
            marks = entry.get("marks_obtained")

            if entry["is_absent"] and marks is not None:
                raise serializers.ValidationError(
                    {"entries": "An absent student cannot be given marks."}
                )
            if marks is not None and marks > exam.full_marks:
                raise serializers.ValidationError(
                    {"entries": f"Marks cannot exceed the full marks of {exam.full_marks}."}
                )
            if marks is not None and marks < 0:
                raise serializers.ValidationError({"entries": "Marks cannot be negative."})

        return attrs

    @transaction.atomic
    def create(self, validated_data):
        user = get_user_by_context(self.context)
        exam = get_object_or_404(
            InternalExam.objects.select_for_update(), pk=self.context["exam"].pk, is_archived=False
        )
        self.context["exam"] = exam
        self.validate(validated_data)
        entries = validated_data["entries"]
        by_id = self.resolve_enrollments(exam.allocation, entries)

        for entry in entries:
            InternalExamMark.objects.update_or_create(
                exam=exam,
                enrollment=by_id[entry["enrollment"]],
                is_archived=False,
                defaults={
                    "marks_obtained": entry.get("marks_obtained"),
                    "is_absent": entry["is_absent"],
                    "updated_by": user,
                },
                create_defaults={
                    "marks_obtained": entry.get("marks_obtained"),
                    "is_absent": entry["is_absent"],
                    "created_by": user,
                },
            )

        return {"count": len(entries)}

    def to_representation(self, instance):
        return {"message": f"{instance['count']} marks saved.", "saved": instance["count"]}


# Assignments
# ------------------------------------------------------------------------------------


class AssignmentListSerializer(serializers.ModelSerializer):
    subject_code = serializers.CharField(source="allocation.subject.code", read_only=True)
    evaluated_count = serializers.IntegerField(read_only=True)
    done_count = serializers.IntegerField(read_only=True)

    class Meta:
        model = Assignment
        fields: tuple[str, ...] = (
            "id",
            "uuid",
            "allocation",
            "subject_code",
            "title",
            "assigned_date",
            "due_date",
            "evaluated_count",
            "done_count",
            "is_active",
        )


class AssignmentAttachmentSerializer(serializers.ModelSerializer):
    class Meta:
        model = AssignmentAttachment
        fields = ("id", "name", "size")
        read_only_fields = fields


class AssignmentRetrieveSerializer(AssignmentListSerializer):
    attachments = serializers.SerializerMethodField()

    class Meta(AssignmentListSerializer.Meta):
        fields = (*AssignmentListSerializer.Meta.fields, "description", "attachments")

    def get_attachments(self, obj) -> list[dict]:
        return list(
            AssignmentAttachmentSerializer(
                [row for row in obj.attachments.all() if not row.is_archived], many=True
            ).data
        )


class AssignmentDescriptionField(serializers.JSONField):
    def to_internal_value(self, data):
        if isinstance(data, str):
            try:
                data = json.loads(data)
            except (ValueError, RecursionError) as error:
                raise serializers.ValidationError("Enter a valid task description.") from error
        return super().to_internal_value(data)


class AssignmentWriteSerializer(AuditedModelSerializer):
    description = AssignmentDescriptionField(
        required=False, validators=[validate_assignment_description]
    )
    new_files = serializers.ListField(
        child=serializers.FileField(), required=False, write_only=True
    )
    remove_attachments = serializers.ListField(
        child=serializers.IntegerField(min_value=1), required=False, write_only=True
    )

    def to_internal_value(self, data):
        # Multipart forms represent a cleared optional date as an empty string.
        # The nested multipart parser returns a plain dict, so DRF's usual
        # HTML-input null conversion does not run for this field.
        if isinstance(data, Mapping) and data.get("due_date") == "":
            data = data.copy()
            data["due_date"] = None
        return super().to_internal_value(data)

    def validate_new_files(self, files):
        if len(files) > MAX_ASSIGNMENT_ATTACHMENTS:
            raise serializers.ValidationError("Attach up to five files per assignment.")
        for file in files:
            if any(ord(char) < 32 or ord(char) == 127 for char in file.name):
                raise serializers.ValidationError("Use filenames without control characters.")
            FileExtensionValidator(ATTACHMENT_EXTENSIONS)(file)
            if file.size > MAX_ATTACHMENT_BYTES:
                raise serializers.ValidationError(
                    f"{file.name}: each file must be 10 MB or smaller."
                )
        return files

    def validate(self, attrs):
        if self.instance:
            validate_allocation_is_writable(self.instance.allocation)
        removes = attrs.get("remove_attachments", [])
        live = list(self.instance.attachments.filter(is_archived=False)) if self.instance else []
        if len(set(removes)) != len(removes) or not set(removes).issubset({row.id for row in live}):
            raise serializers.ValidationError(
                {"remove_attachments": "Choose attachments belonging to this assignment."}
            )
        if len(live) - len(removes) + len(attrs.get("new_files", [])) > MAX_ASSIGNMENT_ATTACHMENTS:
            raise serializers.ValidationError(
                {"new_files": "Attach up to five files per assignment."}
            )
        return super().validate(attrs)

    def _persist(self, validated_data, instance=None):
        files = validated_data.pop("new_files", [])
        removes = validated_data.pop("remove_attachments", [])
        saved_files = []
        try:
            with transaction.atomic():
                assignment = (
                    super().update(instance, validated_data)
                    if instance
                    else super().create(validated_data)
                )
                actor = get_user_by_context(self.context)
                for attachment in assignment.attachments.filter(pk__in=removes, is_archived=False):
                    attachment.is_archived = True
                    attachment.updated_by = actor
                    attachment.save()
                for file in files:
                    attachment = AssignmentAttachment(
                        assignment=assignment,
                        file=file,
                        size=file.size,
                        name=Path(file.name.replace("\\", "/")).name,
                        created_by=actor,
                    )
                    saved_files.append(attachment.file)
                    attachment.save()
                return assignment
        except Exception:
            # Storage isn't transactional. Remove only newly uploaded files on rollback.
            for file in saved_files:
                if file._committed:
                    file.storage.delete(file.name)
            raise

    def create(self, validated_data):
        return self._persist(validated_data)

    def update(self, instance, validated_data):
        return self._persist(validated_data, instance)


class AssignmentCreateSerializer(OwnAllocationMixin, AssignmentWriteSerializer):
    class Meta:
        model = Assignment
        fields = (
            "allocation",
            "title",
            "assigned_date",
            "due_date",
            "description",
            "new_files",
            "remove_attachments",
        )

    to_representation = created("Assignment")


class AssignmentPatchSerializer(AssignmentWriteSerializer):
    class Meta:
        model = Assignment
        fields = (
            "title",
            "assigned_date",
            "due_date",
            "is_active",
            "description",
            "new_files",
            "remove_attachments",
        )

    to_representation = updated("Assignment")


class AssignmentSubmissionReadSerializer(serializers.ModelSerializer):
    roll_number = serializers.CharField(source="enrollment.student.roll_number", read_only=True)
    full_name = serializers.CharField(source="enrollment.student.full_name", read_only=True)

    class Meta:
        model = AssignmentSubmission
        fields = ("id", "enrollment", "roll_number", "full_name", "status", "remarks")


class AssignmentSubmissionEntrySerializer(serializers.Serializer):
    enrollment = serializers.IntegerField()
    status = serializers.ChoiceField(choices=AssignmentStatus.choices())
    remarks = serializers.CharField(required=False, allow_blank=True, default="")


class AssignmentSubmissionBulkSerializer(RosterEntryMixin, serializers.Serializer):
    """Set done / partial / not done for a whole class in one call."""

    entries = AssignmentSubmissionEntrySerializer(many=True, allow_empty=False)

    def validate(self, attrs):
        validate_allocation_is_writable(self.context["assignment"].allocation)
        return super().validate(attrs)

    @transaction.atomic
    def create(self, validated_data):
        user = get_user_by_context(self.context)
        assignment: Assignment = self.context["assignment"]
        entries = validated_data["entries"]
        by_id = self.resolve_enrollments(assignment.allocation, entries)

        for entry in entries:
            AssignmentSubmission.objects.update_or_create(
                assignment=assignment,
                enrollment=by_id[entry["enrollment"]],
                is_archived=False,
                defaults={
                    "status": entry["status"],
                    "remarks": entry.get("remarks", ""),
                    "updated_by": user,
                },
                create_defaults={
                    "status": entry["status"],
                    "remarks": entry.get("remarks", ""),
                    "created_by": user,
                },
            )

        return {"count": len(entries)}

    def to_representation(self, instance):
        return {"message": f"{instance['count']} submissions saved.", "saved": instance["count"]}


# Class performance
# ------------------------------------------------------------------------------------


class ClassPerformanceEntrySerializer(serializers.Serializer):
    enrollment = serializers.IntegerField()
    score = serializers.IntegerField(min_value=1, max_value=10, allow_null=True)
    remarks = serializers.CharField(required=False, allow_blank=True, default="")


class ClassPerformanceBulkSerializer(OwnAllocationMixin, RosterEntryMixin, serializers.Serializer):
    """Save or clear holistic ratings without inventing scores for untouched students."""

    allocation = serializers.PrimaryKeyRelatedField(
        queryset=SubjectAllocation.objects.filter(is_archived=False)
    )
    entries = ClassPerformanceEntrySerializer(many=True, allow_empty=False)

    @transaction.atomic
    def create(self, validated_data):
        user = get_user_by_context(self.context)
        allocation = validated_data["allocation"]
        entries = validated_data["entries"]
        by_id = self.resolve_enrollments(allocation, entries)
        saved = cleared = 0

        for entry in entries:
            enrollment = by_id[entry["enrollment"]]
            if entry["score"] is None:
                rating = ClassPerformanceRating.objects.filter(
                    enrollment=enrollment, is_archived=False
                ).first()
                if rating:
                    rating.is_archived = True
                    rating.updated_by = user
                    rating.save(update_fields=("is_archived", "updated_by", "updated_at"))
                    cleared += 1
                continue

            ClassPerformanceRating.objects.update_or_create(
                enrollment=enrollment,
                is_archived=False,
                defaults={
                    "score": entry["score"],
                    "remarks": entry.get("remarks", ""),
                    "updated_by": user,
                },
                create_defaults={
                    "score": entry["score"],
                    "remarks": entry.get("remarks", ""),
                    "created_by": user,
                },
            )
            saved += 1

        return {"saved": saved, "cleared": cleared}

    def to_representation(self, instance):
        return {
            "message": f"{instance['saved']} class performance ratings saved.",
            **instance,
        }
