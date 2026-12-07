import json
import logging
from contextlib import contextmanager
from functools import wraps

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.paginator import Paginator
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme, urlencode
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_POST
from django_tenants.utils import schema_context
from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.decorators import action
from rest_framework.exceptions import APIException, ValidationError
from rest_framework.generics import CreateAPIView
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.viewsets import ModelViewSet

from control_plane.auth import PLATFORM_JWT_COOKIE, PlatformJWTAuthentication, login_user
from control_plane.forms import TenantForm, TenantUserForm
from control_plane.permissions import IsPlatformUser
from control_plane.serializers import (
    LoginSerializer,
    TenantCreateSerializer,
    TenantListSerializer,
    TenantPatchSerializer,
    TenantRetrieveSerializer,
    TenantUserCreateSerializer,
    TenantUserListSerializer,
    TenantUserPatchSerializer,
    TenantUserRetrieveSerializer,
    prepare_platform_user_audit,
)
from control_plane.throttling import PlatformAdminThrottle
from src.user.constants import STUDENT_ROLE
from src.user.throttling import LoginThrottle
from tenants.models import Tenant
from tenants.provisioning import initialize_tenant

User = get_user_model()
logger = logging.getLogger(__name__)


class ClientProvisioningFailed(APIException):
    status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    default_detail = (
        "Client setup failed and was rolled back. No new client was saved. "
        "Please ask your administrator to check the server logs before trying again."
    )
    default_code = "client_provisioning_failed"


class ClientUserSaveFailed(APIException):
    status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    default_detail = (
        "The user could not be saved and the changes were rolled back. "
        "Please ask your administrator to check the server logs before trying again."
    )
    default_code = "client_user_save_failed"


@contextmanager
def _client_user_write(tenant):
    try:
        with schema_context(tenant.schema_name), transaction.atomic():
            yield
    except (APIException, DjangoValidationError, Http404, PermissionDenied):
        raise
    except IntegrityError:
        logger.exception("Client user constraint conflict", extra={"client_id": tenant.pk})
        raise ValidationError(
            {
                "detail": "A user record conflicts with this change. Check the username and email, then refresh before retrying."
            }
        ) from None
    except Exception:
        logger.exception("Client user save failed", extra={"client_id": tenant.pk})
        raise ClientUserSaveFailed() from None


def _get_client(pk):
    return get_object_or_404(
        Tenant.objects.exclude(schema_name="public").prefetch_related("domains"), pk=pk
    )


def _primary_platform_user(request):
    platform_user = getattr(request, "platform_user", None)
    if platform_user and platform_user.is_active and platform_user.is_platform_admin:
        return platform_user
    return None


def _tenant_queryset(request):
    queryset = (
        Tenant.objects.exclude(schema_name="public")
        .prefetch_related("domains")
        .order_by(
            "is_active",
            "-created_at",
        )
    )

    query = request.GET.get("q", "").strip()
    status_filter = request.GET.get("status", "").strip()

    if query:
        queryset = queryset.filter(Q(name__icontains=query) | Q(subdomain__icontains=query))

    if status_filter == "active":
        queryset = queryset.filter(is_active=True)
    elif status_filter == "suspended":
        queryset = queryset.filter(is_active=False)

    return queryset


def _tenant_stats(tenant_queryset):
    return {
        "total": tenant_queryset.count(),
        "active": tenant_queryset.filter(is_active=True).count(),
        "suspended": tenant_queryset.filter(is_active=False).count(),
        "recent": tenant_queryset.filter(
            created_at__gte=timezone.localtime().replace(
                day=1, hour=0, minute=0, second=0, microsecond=0
            )
        ).count(),
    }


def _tenant_querystring(request):
    params = request.GET.copy()
    params.pop("page", None)
    querystring = params.urlencode()
    return f"?{querystring}" if querystring else ""


def _client_users_queryset():
    return User.objects.filter(is_archived=False).exclude(roles__codename=STUDENT_ROLE)


def _tenant_user_queryset(tenant, request=None):
    with schema_context(tenant.schema_name):
        users = _client_users_queryset()
        if request:
            query = request.GET.get("q", "").strip()
            if query:
                users = users.filter(
                    Q(username__icontains=query)
                    | Q(email__icontains=query)
                    | Q(first_name__icontains=query)
                    | Q(last_name__icontains=query)
                )
            status_filter = request.GET.get("status", "")
            if status_filter in ("active", "disabled"):
                users = users.filter(is_active=status_filter == "active")
        paginator = Paginator(
            users.order_by(
                "-is_superuser",
                "-is_staff",
                "-is_active",
                "username",
            ),
            10,
        )
        page = paginator.get_page(request.GET.get("page", 1) if request else 1)
        page.object_list = list(page.object_list)
        return page


def _user_directory_context(request, tenant):
    page = _tenant_user_queryset(tenant, request)
    return {
        "tenant": tenant,
        "users": page.object_list,
        "page_obj": page,
        "query": request.GET.get("q", "").strip(),
        "status_filter": request.GET.get("status", ""),
        "directory_querystring": _tenant_querystring(request),
        "page_summary": f"Showing {page.start_index()}-{page.end_index()} of {page.paginator.count} users"
        if page.paginator.count
        else "No users to show",
    }


def _tenant_user_stats(tenant):
    with schema_context(tenant.schema_name):
        queryset = _client_users_queryset()
        return {
            "total": queryset.count(),
            "active": queryset.filter(is_active=True).count(),
            "staff": queryset.filter(is_staff=True).count(),
            "admins": queryset.filter(is_superuser=True).count(),
        }


def _render_tenant_form(request, form, api_url, api_method, success_message):
    return render(
        request,
        "control_plane/partials/tenant_form.html",
        {
            "form": form,
            "api_url": api_url,
            "api_method": api_method,
            "success_message": success_message,
            "is_edit": bool(form.instance and form.instance.pk),
            "provisioning_fields": [
                form[name]
                for name in ("university_name", "admin_username", "admin_email", "admin_password")
                if name in form.fields
            ],
        },
    )


def _render_user_form(request, tenant, form, api_url, api_method, success_message):
    return render(
        request,
        "control_plane/partials/user_form.html",
        {
            "tenant": tenant,
            "form": form,
            "api_url": api_url,
            "api_method": api_method,
            "success_message": success_message,
            "is_edit": bool(form.instance and form.instance.pk),
        },
    )


def _attach_form_errors(form, errors):
    for field, messages in errors.items():
        form.add_error(
            field if field in form.fields else None,
            [str(message) for message in messages] if isinstance(messages, list) else str(messages),
        )


def _save_user_form(request, tenant, form, instance=None):
    """Legacy HTML submissions use the same scoped validation as the JSON API."""
    data = form.cleaned_data.copy()
    if not data.get("password"):
        data.pop("password", None)
    serializer_class = TenantUserPatchSerializer if instance else TenantUserCreateSerializer
    serializer = serializer_class(instance, data=data, context={"request": request})
    if not serializer.is_valid():
        _attach_form_errors(form, serializer.errors)
        return None
    try:
        with _client_user_write(tenant):
            user = serializer.save()
            if instance is None:
                initialize_tenant(tenant, user)
            return user
    except APIException as exc:
        form.add_error(None, str(exc.detail))
    except DjangoValidationError as exc:
        _attach_form_errors(
            form, exc.message_dict if hasattr(exc, "message_dict") else {"__all__": exc.messages}
        )
    return None


def _render_tenant_row(request, tenant):
    return render(
        request,
        "control_plane/partials/tenant_row.html",
        {"tenant": tenant},
    )


def _render_user_row(request, user, tenant):
    return render(
        request,
        "control_plane/partials/user_row.html",
        {"user": user, "tenant": tenant},
    )


def _htmx_success_response(body, message=None, toast_type="success", redirect_url=None):
    response = HttpResponse(body)
    response["Content-Type"] = "text/html; charset=utf-8"
    triggers = {"closeModal": True}
    if message:
        triggers["showToast"] = {"type": toast_type, "message": message}
    response["HX-Trigger"] = json.dumps(triggers)
    if redirect_url:
        response["HX-Redirect"] = redirect_url
    return response


def _modal_form_error_response(request, template_name, context):
    response = render(request, template_name, context)
    response["HX-Retarget"] = "#modal-body"
    response["HX-Reswap"] = "innerHTML"
    response["HX-Trigger"] = json.dumps(
        {
            "showToast": {
                "type": "error",
                "message": "Please fix the highlighted fields and try again.",
            }
        }
    )
    return response


class TenantViewset(ModelViewSet):
    permission_classes = (IsPlatformUser,)
    authentication_classes = (PlatformJWTAuthentication,)
    throttle_classes = (PlatformAdminThrottle,)
    serializer_class = TenantListSerializer
    queryset = Tenant.objects.exclude(schema_name="public")
    http_method_names = ("head", "options", "get", "post", "patch")

    def get_serializer_class(self):
        if self.request.method == "GET":
            if self.action == "list":
                return TenantListSerializer
            if self.action == "retrieve":
                return TenantRetrieveSerializer
        if self.request.method == "POST":
            return TenantCreateSerializer
        if self.request.method == "PATCH":
            return TenantPatchSerializer
        return super().get_serializer_class()

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return Tenant.objects.none()
        queryset = (
            Tenant.objects.exclude(schema_name="public")
            .prefetch_related("domains")
            .order_by(
                "is_active",
                "-created_at",
            )
        )

        if getattr(self, "action", None) != "list":
            return queryset

        query = self.request.query_params.get("q", "").strip()
        status_filter = self.request.query_params.get("status", "").strip()

        if query:
            queryset = queryset.filter(Q(name__icontains=query) | Q(subdomain__icontains=query))

        if status_filter == "active":
            queryset = queryset.filter(is_active=True)
        elif status_filter == "suspended":
            queryset = queryset.filter(is_active=False)

        return queryset

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        try:
            tenant = serializer.save()
        except (ValidationError, DjangoValidationError):
            raise
        except IntegrityError:
            # Another request may have claimed the name/domain since validation.
            # The provisioning savepoint has rolled back, so recheck safely.
            self.get_serializer(data=request.data).is_valid(raise_exception=True)
            logger.exception(
                "Client provisioning constraint failure",
                extra={"subdomain": serializer.validated_data["subdomain"]},
            )
            raise ClientProvisioningFailed() from None
        except Exception:
            # Provisioning owns its transaction; this boundary reports an
            # unexpected failure without returning a raw HTML 500 page.
            logger.exception(
                "Client provisioning failed",
                extra={"subdomain": serializer.validated_data["subdomain"]},
            )
            raise ClientProvisioningFailed() from None

        out_serializer = TenantRetrieveSerializer(tenant, context={"request": request})
        headers = self.get_success_headers(out_serializer.data)
        return Response(out_serializer.data, status=status.HTTP_201_CREATED, headers=headers)

    def update(self, request, *args, **kwargs):
        try:
            with transaction.atomic():
                return super().update(request, *args, **kwargs)
        except IntegrityError:
            logger.exception("Client update constraint conflict")
            raise ValidationError(
                {
                    "detail": "Another client uses this name or domain. Refresh the directory and check your changes."
                }
            ) from None

    @extend_schema(request=None)
    @action(detail=True, methods=["post"])
    def activate(self, request, pk=None):
        tenant = self.get_object()
        tenant.activate()
        return Response({"message": "Account activated successfully."}, status=status.HTTP_200_OK)

    @extend_schema(request=None)
    @action(detail=True, methods=["post"])
    def deactivate(self, request, pk=None):
        tenant = self.get_object()
        tenant.suspend()
        return Response({"message": "Account deactivated successfully."}, status=status.HTTP_200_OK)


class TenantUserViewset(ModelViewSet):
    permission_classes = (IsPlatformUser,)
    authentication_classes = (PlatformJWTAuthentication,)
    throttle_classes = (PlatformAdminThrottle,)
    http_method_names = ("get", "post", "patch", "head", "options")
    serializer_class = TenantUserListSerializer

    def get_tenant(self):
        if not hasattr(self, "_tenant"):
            self._tenant = get_object_or_404(
                Tenant.objects.exclude(schema_name="public"),
                id=self.kwargs.get("client_id"),
            )
        return self._tenant

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return User.objects.none()

        queryset = _client_users_queryset().order_by(
            "-is_superuser",
            "-is_staff",
            "-is_active",
            "username",
        )

        if self.action != "list":
            return queryset

        query = self.request.query_params.get("q", "").strip()
        status_filter = self.request.query_params.get("status", "").strip()

        if query:
            queryset = queryset.filter(
                Q(username__icontains=query)
                | Q(email__icontains=query)
                | Q(first_name__icontains=query)
                | Q(last_name__icontains=query)
            )

        if status_filter == "active":
            queryset = queryset.filter(is_active=True)
        elif status_filter == "disabled":
            queryset = queryset.filter(is_active=False)

        return queryset

    def get_serializer_class(self):
        if self.action == "list":
            return TenantUserListSerializer
        if self.action == "retrieve":
            return TenantUserRetrieveSerializer
        if self.action == "create":
            return TenantUserCreateSerializer
        if self.action in ["update", "partial_update"]:
            return TenantUserPatchSerializer
        return self.serializer_class

    def perform_create(self, serializer):
        tenant = self.get_tenant()
        with schema_context(tenant.schema_name):
            user = serializer.save()
            initialize_tenant(tenant, user)

    def perform_update(self, serializer):
        tenant = self.get_tenant()
        with schema_context(tenant.schema_name):
            serializer.save()

    def list(self, request, *args, **kwargs):
        tenant = self.get_tenant()
        with schema_context(tenant.schema_name):
            return super().list(request, *args, **kwargs)

    def retrieve(self, request, *args, **kwargs):
        tenant = self.get_tenant()
        with schema_context(tenant.schema_name):
            return super().retrieve(request, *args, **kwargs)

    def create(self, request, *args, **kwargs):
        tenant = self.get_tenant()
        with _client_user_write(tenant):
            return super().create(request, *args, **kwargs)

    def update(self, request, *args, **kwargs):
        tenant = self.get_tenant()
        with _client_user_write(tenant):
            return super().update(request, *args, **kwargs)

    def partial_update(self, request, *args, **kwargs):
        tenant = self.get_tenant()
        with schema_context(tenant.schema_name):
            return super().partial_update(request, *args, **kwargs)

    def destroy(self, request, *args, **kwargs):
        tenant = self.get_tenant()
        with schema_context(tenant.schema_name):
            return super().destroy(request, *args, **kwargs)


class LoginAPIView(CreateAPIView):
    authentication_classes = ()
    permission_classes = (AllowAny,)
    throttle_classes = (LoginThrottle,)
    serializer_class = LoginSerializer

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        validated_data = serializer.validated_data
        username = validated_data["username"]
        password = validated_data["password"]

        data, error = login_user(username, password)
        if error:
            return Response({"error": error}, status=status.HTTP_400_BAD_REQUEST)

        response = Response(data, status=status.HTTP_200_OK)
        response.set_cookie(
            PLATFORM_JWT_COOKIE,
            data["token"],
            max_age=60 * 60,
            httponly=True,
            samesite="Lax",
            secure=not settings.DEBUG,
            path="/",
        )
        return response


def platform_admin_required(view_func):
    @never_cache
    @wraps(view_func)
    def _wrapped(request, *args, **kwargs):
        if _primary_platform_user(request) is None:
            login_url = reverse("login")
            return redirect(f"{login_url}?{urlencode({'next': request.get_full_path()})}")

        return view_func(request, *args, **kwargs)

    return _wrapped


@never_cache
def accounts_login_page(request):
    next_url = request.GET.get("next", "/dashboard")
    if not url_has_allowed_host_and_scheme(
        next_url, allowed_hosts={request.get_host()}, require_https=request.is_secure()
    ):
        next_url = "/dashboard"

    if _primary_platform_user(request):
        return redirect(next_url)

    return render(request, "control_plane/login.html", {"next": next_url})


@require_POST
@csrf_protect
@never_cache
def accounts_logout(request):
    response = redirect("login")
    response.delete_cookie(PLATFORM_JWT_COOKIE, path="/")
    return response


@platform_admin_required
def tenants_list_page(request):
    tenants_queryset = _tenant_queryset(request)
    paginator = Paginator(tenants_queryset, 10)
    page_number = request.GET.get("page", 1)
    page_obj = paginator.get_page(page_number)
    total_clients = paginator.count
    if total_clients:
        page_summary = (
            f"Showing {page_obj.start_index()}-{page_obj.end_index()} of {total_clients} clients"
        )
    else:
        page_summary = "No clients to show"
    return render(
        request,
        "control_plane/tenants_list.html",
        {
            "tenants": page_obj.object_list,
            "form": TenantForm(),
            "stats": _tenant_stats(tenants_queryset),
            "query": request.GET.get("q", "").strip(),
            "status_filter": request.GET.get("status", "").strip(),
            "page_obj": page_obj,
            "tenant_querystring": _tenant_querystring(request),
            "page_summary": page_summary,
        },
    )


@platform_admin_required
def dashboard_page(request):
    tenants = _tenant_queryset(request)
    return render(
        request,
        "control_plane/dashboard.html",
        {
            "stats": _tenant_stats(tenants),
        },
    )


@platform_admin_required
def tenant_detail_page(request, pk):
    tenant = _get_client(pk)
    user_stats = _tenant_user_stats(tenant)
    return render(
        request,
        "control_plane/tenant_detail.html",
        {
            "tenant": tenant,
            "user_stats": user_stats,
            "primary_domain": tenant.domains.filter(is_primary=True).first(),
        },
    )


@platform_admin_required
def tenant_create(request):
    form = TenantForm()

    return _render_tenant_form(
        request,
        form,
        reverse("control_plane:tenant-list"),
        "POST",
        "Client created successfully.",
    )


@platform_admin_required
def tenant_edit(request, pk):
    tenant = _get_client(pk)
    form = TenantForm(instance=tenant)

    return _render_tenant_form(
        request,
        form,
        reverse("control_plane:tenant-detail", args=[pk]),
        "PATCH",
        "Client updated successfully.",
    )


@platform_admin_required
@require_POST
def tenant_update(request, pk):
    tenant = _get_client(pk)
    form = TenantForm(request.POST, instance=tenant)
    if form.is_valid():
        serializer = TenantPatchSerializer(_get_client(pk), data=form.cleaned_data)
        if serializer.is_valid():
            try:
                with transaction.atomic():
                    serializer.save()
                return redirect(reverse("tenants-list"))
            except IntegrityError:
                logger.exception("Client HTML update constraint conflict")
                form.add_error(
                    None, "Another client uses this name or domain. Refresh and check your changes."
                )
        else:
            _attach_form_errors(form, serializer.errors)

    return _render_tenant_form(
        request,
        form,
        reverse("control_plane:tenant-detail", args=[pk]),
        "PATCH",
        "Client updated successfully.",
    )


@platform_admin_required
@require_POST
def tenant_activate(request, pk):
    tenant = _get_client(pk)
    tenant.activate()
    if request.headers.get("HX-Request"):
        return _htmx_success_response(
            render_to_string(
                "control_plane/partials/tenant_row.html",
                {"tenant": tenant},
                request=request,
            ),
            message="Client activated.",
        )
    return redirect(reverse("tenants-list"))


@platform_admin_required
@require_POST
def tenant_deactivate(request, pk):
    tenant = _get_client(pk)
    tenant.suspend()
    if request.headers.get("HX-Request"):
        return _htmx_success_response(
            render_to_string(
                "control_plane/partials/tenant_row.html",
                {"tenant": tenant},
                request=request,
            ),
            message="Client suspended.",
        )
    return redirect(reverse("tenants-list"))


@platform_admin_required
def tenant_action_confirm(request, pk, action):
    tenant = _get_client(pk)

    if action == "activate":
        action_url = reverse("control_plane:tenant-activate", args=[pk])
        title = "Activate client"
        message = f"Bring {tenant.name} back online for staff and users?"
        button_label = "Activate client"
        button_class = "bg-emerald-600 text-white hover:bg-emerald-500"
        api_method = "POST"
        api_payload = {}
        success_message = "Client activated."
    elif action == "deactivate":
        action_url = reverse("control_plane:tenant-deactivate", args=[pk])
        title = "Suspend client"
        message = f"Suspend {tenant.name} and block access for everyone inside the client schema?"
        button_label = "Suspend client"
        button_class = "bg-amber-500 text-white hover:bg-amber-400"
        api_method = "POST"
        api_payload = {}
        success_message = "Client suspended."
    else:
        raise Http404("Unknown action")

    return render(
        request,
        "control_plane/partials/confirm_modal.html",
        {
            "title": title,
            "message": message,
            "action_url": action_url,
            "api_method": api_method,
            "api_payload": api_payload,
            "success_message": success_message,
            "button_label": button_label,
            "button_class": button_class,
        },
    )


@platform_admin_required
def tenant_users_page(request, tenant_pk):
    tenant = _get_client(tenant_pk)
    return render(
        request,
        "control_plane/users_list.html",
        {
            **_user_directory_context(request, tenant),
            "form": TenantUserForm(),
            "stats": _tenant_user_stats(tenant),
        },
    )


@platform_admin_required
def tenant_users_list_partial(request, tenant_pk):
    tenant = _get_client(tenant_pk)
    return render(
        request,
        "control_plane/partials/users_table.html",
        _user_directory_context(request, tenant),
    )


@platform_admin_required
def tenant_user_create_view(request, tenant_pk):
    tenant = _get_client(tenant_pk)

    if request.method == "POST":
        with schema_context(tenant.schema_name), transaction.atomic():
            form = TenantUserForm(request.POST)
            if form.is_valid() and _save_user_form(request, tenant, form) is not None:
                return redirect(reverse("tenant-users", args=[tenant_pk]))
    else:
        form = TenantUserForm()

    return _render_user_form(
        request,
        tenant,
        form,
        reverse("control_plane:tenant-user-list", args=[tenant_pk]),
        "POST",
        "User created successfully.",
    )


@platform_admin_required
def tenant_user_edit(request, tenant_pk, pk):
    tenant = _get_client(tenant_pk)
    with schema_context(tenant.schema_name):
        user = get_object_or_404(_client_users_queryset(), pk=pk)

    form = TenantUserForm(instance=user)
    return _render_user_form(
        request,
        tenant,
        form,
        reverse("control_plane:tenant-user-detail", args=[tenant_pk, pk]),
        "PATCH",
        "User updated successfully.",
    )


@platform_admin_required
@require_POST
def tenant_user_update(request, tenant_pk, pk):
    tenant = _get_client(tenant_pk)
    with schema_context(tenant.schema_name), transaction.atomic():
        user = get_object_or_404(_client_users_queryset(), pk=pk)
        form = TenantUserForm(request.POST, instance=user)
        valid = form.is_valid()
        if valid:
            user = _save_user_form(
                request, tenant, form, get_object_or_404(_client_users_queryset(), pk=pk)
            )
            valid = user is not None

    if valid:
        if request.headers.get("HX-Request"):
            return _htmx_success_response(
                render_to_string(
                    "control_plane/partials/user_row.html",
                    {"user": user, "tenant": tenant},
                    request=request,
                ),
                message="User updated successfully.",
            )
        return redirect(reverse("tenant-users", args=[tenant_pk]))

    return _render_user_form(
        request,
        tenant,
        form,
        reverse("control_plane:tenant-user-detail", args=[tenant_pk, pk]),
        "PATCH",
        "User updated successfully.",
    )


@platform_admin_required
def tenant_user_action_confirm(request, tenant_pk, pk, action):
    tenant = _get_client(tenant_pk)
    with schema_context(tenant.schema_name):
        user = get_object_or_404(_client_users_queryset(), pk=pk)

    if action == "activate":
        action_url = reverse("control_plane:tenant-user-detail", args=[tenant_pk, pk])
        title = "Activate user"
        message = f"Restore access for {user.username} in {tenant.name}?"
        button_label = "Activate user"
        button_class = "bg-emerald-600 text-white hover:bg-emerald-500"
        api_method = "PATCH"
        api_payload = {"is_active": True}
        success_message = "User activated."
    elif action == "deactivate":
        action_url = reverse("control_plane:tenant-user-detail", args=[tenant_pk, pk])
        title = "Deactivate user"
        message = f"Disable {user.username} in {tenant.name} without deleting their account?"
        button_label = "Deactivate user"
        button_class = "bg-amber-500 text-white hover:bg-amber-400"
        api_method = "PATCH"
        api_payload = {"is_active": False}
        success_message = "User disabled."
    else:
        raise Http404("Unknown action")

    return render(
        request,
        "control_plane/partials/confirm_modal.html",
        {
            "title": title,
            "message": message,
            "action_url": action_url,
            "api_method": api_method,
            "api_payload": api_payload,
            "success_message": success_message,
            "button_label": button_label,
            "button_class": button_class,
        },
    )


@platform_admin_required
@require_POST
def tenant_user_activate(request, tenant_pk, pk):
    tenant = _get_client(tenant_pk)
    with schema_context(tenant.schema_name):
        user = get_object_or_404(_client_users_queryset(), pk=pk)
        user.is_active = True
        prepare_platform_user_audit(user, request, "activated client user")
        user.save()

    if request.headers.get("HX-Request"):
        return _htmx_success_response(
            render_to_string(
                "control_plane/partials/user_row.html",
                {"user": user, "tenant": tenant},
                request=request,
            ),
            message="User activated.",
        )
    return redirect(reverse("tenant-users", args=[tenant_pk]))


@platform_admin_required
@require_POST
def tenant_user_deactivate(request, tenant_pk, pk):
    tenant = _get_client(tenant_pk)
    with schema_context(tenant.schema_name):
        user = get_object_or_404(_client_users_queryset(), pk=pk)
        user.is_active = False
        prepare_platform_user_audit(user, request, "disabled client user")
        user.save()

    if request.headers.get("HX-Request"):
        return _htmx_success_response(
            render_to_string(
                "control_plane/partials/user_row.html",
                {"user": user, "tenant": tenant},
                request=request,
            ),
            message="User disabled.",
        )
    return redirect(reverse("tenant-users", args=[tenant_pk]))
