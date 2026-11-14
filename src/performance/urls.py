from django.urls import include, path
from rest_framework.routers import DefaultRouter

from .analytics import (
    AttendanceAttentionView,
    BatchSemesterPerformanceReportView,
    ClassStudentDetailView,
    ClassStudentSummaryView,
    ClassSummaryView,
    ManagementAttendanceReportView,
    ManagementStudentReportView,
    OverviewView,
)
from .assignment_drafts import AssignmentDraftView
from .calendar_views import ClassCalendarView
from .internal_evaluation import InternalEvaluationPDFView, InternalEvaluationView
from .student_portal import (
    StudentPortalAssignmentAttachmentView,
    StudentPortalAssignmentView,
    StudentPortalAttendanceView,
    StudentPortalOverviewView,
    StudentPortalSubjectView,
)
from .views import (
    AssignmentSubmissionView,
    AssignmentViewSet,
    AttendanceSessionViewSet,
    ClassPerformanceView,
    InternalExamMarkView,
    InternalExamViewSet,
    PerformanceWeightConfigurationView,
    RosterView,
)

router = DefaultRouter(trailing_slash=False)
router.register("attendance-sessions", AttendanceSessionViewSet, basename="attendance-session")
router.register("internal-exams", InternalExamViewSet, basename="internal-exam")
router.register("assignments", AssignmentViewSet, basename="assignment")

urlpatterns = [
    path(
        "allocations/<int:allocation_id>/assignment-draft",
        AssignmentDraftView.as_view(),
        name="assignment-draft",
    ),
    path(
        "student-portal/assignments/<int:assignment_id>",
        StudentPortalAssignmentView.as_view(),
        name="student-portal-assignment",
    ),
    path(
        "student-portal/assignments/<int:assignment_id>/attachments/<int:attachment_id>",
        StudentPortalAssignmentAttachmentView.as_view(),
        name="student-portal-assignment-attachment",
    ),
    path(
        "allocations/<int:allocation_id>/internal-evaluation",
        InternalEvaluationView.as_view(),
        name="internal-evaluation",
    ),
    path(
        "allocations/<int:allocation_id>/internal-evaluation/pdf",
        InternalEvaluationPDFView.as_view(),
        name="internal-evaluation-pdf",
    ),
    path("calendar/class", ClassCalendarView.as_view(), name="class-calendar"),
    path(
        "student-portal/overview",
        StudentPortalOverviewView.as_view(),
        name="student-portal-overview",
    ),
    path(
        "student-portal/subjects/<int:enrollment_id>",
        StudentPortalSubjectView.as_view(),
        name="student-portal-subject",
    ),
    path(
        "student-portal/subjects/<int:enrollment_id>/attendance",
        StudentPortalAttendanceView.as_view(),
        name="student-portal-attendance",
    ),
    path(
        "settings/performance-weights",
        PerformanceWeightConfigurationView.as_view(),
        name="performance-weight-configuration",
    ),
    path("roster", RosterView.as_view(), name="roster"),
    path("class-performance", ClassPerformanceView.as_view(), name="class-performance"),
    # Aggregate reads for the teacher-facing screens
    path("analytics/overview", OverviewView.as_view(), name="analytics-overview"),
    path(
        "analytics/attendance-attention",
        AttendanceAttentionView.as_view(),
        name="analytics-attendance-attention",
    ),
    path(
        "analytics/students/<int:student_id>/report",
        ManagementStudentReportView.as_view(),
        name="analytics-management-student-report",
    ),
    path(
        "analytics/batch-semester-report",
        BatchSemesterPerformanceReportView.as_view(),
        name="analytics-batch-semester-report",
    ),
    path(
        "analytics/management-attendance-report",
        ManagementAttendanceReportView.as_view(),
        name="analytics-management-attendance-report",
    ),
    path("analytics/classes", ClassSummaryView.as_view(), name="analytics-classes"),
    path(
        "analytics/classes/<int:allocation_id>/students",
        ClassStudentSummaryView.as_view(),
        name="analytics-class-students",
    ),
    path(
        "analytics/classes/<int:allocation_id>/students/<int:enrollment_id>",
        ClassStudentDetailView.as_view(),
        name="analytics-class-student-detail",
    ),
    path(
        "internal-exams/<int:exam_id>/marks",
        InternalExamMarkView.as_view(),
        name="internal-exam-marks",
    ),
    path(
        "assignments/<int:assignment_id>/submissions",
        AssignmentSubmissionView.as_view(),
        name="assignment-submissions",
    ),
    path("", include(router.urls)),
]
