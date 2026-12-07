from typing import ClassVar

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import serializers

from src.user.validators import CustomUsernameValidator
from tenants.models import Domain, Tenant
from tenants.provisioning import provision_tenant
from tenants.validators import RESERVED_SUBDOMAINS, subdomain_validator

User = get_user_model()


def _validate_subdomain(value, instance=None):
    value = value.strip().lower()
    subdomain_validator(value)
    if value in RESERVED_SUBDOMAINS:
        raise serializers.ValidationError("This subdomain is reserved.")
    tenants = Tenant.objects.all()
    if instance:
        tenants = tenants.exclude(pk=instance.pk)
    if tenants.filter(subdomain=value).exists() or tenants.filter(schema_name=value).exists():
        raise serializers.ValidationError("A client already uses this subdomain or schema.")
    domains = Domain.objects.filter(domain=f"{value}.{settings.PRIMARY_DOMAIN_SUFFIX}")
    if instance:
        domains = domains.exclude(tenant=instance)
    if domains.exists():
        raise serializers.ValidationError("This domain is already assigned to another client.")
    return value


def _validate_account_identity(field, value, instance=None):
    value = value.strip()
    if field == "email":
        value = value.lower()
    users = User.objects.all()
    if instance:
        users = users.exclude(pk=instance.pk)
    if users.filter(**{f"{field}__iexact": value}).exists():
        raise serializers.ValidationError(
            f"A user with this {field} already exists in this client."
        )
    return value


def _validate_account_password(password, username, email):
    try:
        validate_password(password, user=User(username=username, email=email))
    except DjangoValidationError as exc:
        raise serializers.ValidationError(exc.messages) from exc


def prepare_platform_user_audit(user, request, action):
    """Keep public PlatformUser identities out of tenant User foreign keys."""
    actor = getattr(request, "user", None) or getattr(request, "platform_user", None)
    if not getattr(actor, "is_platform_admin", False):
        actor = getattr(request, "platform_user", None)
    user._history_user = None
    user._change_reason = f"Platform administrator {getattr(actor, 'pk', 'unknown')}: {action}"


class TenantListSerializer(serializers.ModelSerializer):
    class Meta:
        model = Tenant
        fields: ClassVar[tuple[str, ...]] = (
            "id",
            "name",
            "subdomain",
            "is_active",
            "created_at",
            "activated_at",
            "suspended_at",
        )


class TenantRetrieveSerializer(serializers.ModelSerializer):
    class Meta:
        model = Tenant
        fields: ClassVar[tuple[str, ...]] = (
            "id",
            "name",
            "subdomain",
            "is_active",
            "created_at",
            "activated_at",
            "suspended_at",
        )


class TenantCreateSerializer(serializers.ModelSerializer):
    name = serializers.CharField(max_length=150)
    subdomain = serializers.CharField(
        min_length=3,
        max_length=63,
        validators=[subdomain_validator],
    )
    university_name = serializers.CharField(max_length=150, write_only=True)
    admin_username = serializers.CharField(
        max_length=30, validators=[CustomUsernameValidator()], write_only=True
    )
    admin_email = serializers.EmailField(write_only=True)
    admin_password = serializers.CharField(write_only=True, trim_whitespace=False)

    def validate_subdomain(self, value):
        return _validate_subdomain(value)

    def validate_name(self, value):
        if Tenant.objects.filter(name=value).exists():
            raise serializers.ValidationError("A client with this name already exists.")
        return value

    def validate_admin_email(self, value):
        return value.lower()

    def validate(self, attrs):
        try:
            _validate_account_password(
                attrs["admin_password"], attrs["admin_username"], attrs["admin_email"]
            )
        except serializers.ValidationError as exc:
            raise serializers.ValidationError({"admin_password": exc.detail}) from exc
        return attrs

    class Meta:
        model = Tenant
        fields: ClassVar[tuple[str, ...]] = (
            "id",
            "name",
            "subdomain",
            "is_active",
            "university_name",
            "admin_username",
            "admin_email",
            "admin_password",
        )

    def create(self, validated_data):
        validated_data.setdefault("is_active", True)
        return provision_tenant(**validated_data)


class TenantPatchSerializer(serializers.ModelSerializer):
    subdomain = serializers.CharField(min_length=3, max_length=63, required=False)

    def validate_subdomain(self, value):
        return _validate_subdomain(value, self.instance)

    class Meta:
        model = Tenant
        fields: ClassVar[tuple[str, ...]] = ("id", "name", "subdomain", "is_active")

    def update(self, instance, validated_data):
        new_subdomain = validated_data.get("subdomain")

        if new_subdomain and new_subdomain != instance.subdomain:
            Domain.objects.update_or_create(
                tenant=instance,
                is_primary=True,
                defaults={"domain": f"{new_subdomain}.{settings.PRIMARY_DOMAIN_SUFFIX}"},
            )

            instance.subdomain = new_subdomain

        instance.name = validated_data.get("name", instance.name)
        instance.save()

        if "is_active" in validated_data:
            if validated_data["is_active"]:
                instance.activate()
            else:
                instance.suspend()

        return instance


class TenantUserListSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields: ClassVar[tuple[str, ...]] = (
            "id",
            "username",
            "email",
            "first_name",
            "last_name",
            "phone_no",
            "is_staff",
            "is_superuser",
            "is_active",
        )


class TenantUserRetrieveSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields: ClassVar[tuple[str, ...]] = (
            "id",
            "username",
            "email",
            "first_name",
            "last_name",
            "phone_no",
            "is_staff",
            "is_superuser",
            "is_active",
        )


class TenantUserCreateSerializer(serializers.ModelSerializer):
    username = serializers.CharField(max_length=30, validators=[CustomUsernameValidator()])
    email = serializers.EmailField()
    password = serializers.CharField(write_only=True, trim_whitespace=False)
    is_superuser = serializers.BooleanField(required=False, default=False)
    is_active = serializers.BooleanField(required=False, default=True)

    class Meta:
        model = User
        fields: ClassVar[tuple[str, ...]] = (
            "id",
            "username",
            "email",
            "first_name",
            "last_name",
            "phone_no",
            "is_staff",
            "is_superuser",
            "password",
            "is_active",
        )

    def validate_username(self, value):
        return _validate_account_identity("username", value)

    def validate_email(self, value):
        return _validate_account_identity("email", value)

    def validate(self, attrs):
        try:
            _validate_account_password(attrs["password"], attrs["username"], attrs["email"])
        except serializers.ValidationError as exc:
            raise serializers.ValidationError({"password": exc.detail}) from exc
        return attrs

    def create(self, validated_data):
        password = validated_data.pop("password")
        validated_data["is_staff"] = validated_data.get("is_staff", True) or validated_data.get(
            "is_superuser", False
        )
        user = User(**validated_data, must_change_password=True)
        prepare_platform_user_audit(user, self.context.get("request"), "created client user")
        user.set_password(password)
        user.full_clean(exclude=["created_by"])
        user.save()
        return user


class TenantUserPatchSerializer(serializers.ModelSerializer):
    password = serializers.CharField(
        write_only=True, required=False, allow_blank=False, trim_whitespace=False
    )

    class Meta:
        model = User
        fields: ClassVar[tuple[str, ...]] = (
            "username",
            "email",
            "first_name",
            "last_name",
            "phone_no",
            "is_staff",
            "password",
            "is_superuser",
            "is_active",
        )

    def validate_username(self, value):
        return _validate_account_identity("username", value, self.instance)

    def validate_email(self, value):
        return _validate_account_identity("email", value, self.instance)

    def validate(self, attrs):
        if "password" in attrs:
            try:
                _validate_account_password(
                    attrs["password"],
                    attrs.get("username", self.instance.username),
                    attrs.get("email", self.instance.email),
                )
            except serializers.ValidationError as exc:
                raise serializers.ValidationError({"password": exc.detail}) from exc
        return attrs

    def update(self, instance, validated_data):
        password = validated_data.pop("password", None)

        # update normal fields
        for attr, value in validated_data.items():
            setattr(instance, attr, value)

        if instance.is_superuser:
            instance.is_staff = True

        # handle password separately
        if password:
            instance.set_password(password)
            instance.must_change_password = True

        prepare_platform_user_audit(instance, self.context.get("request"), "updated client user")
        instance.full_clean(exclude=["created_by"])
        instance.save()
        return instance


class LoginSerializer(serializers.Serializer):
    username = serializers.CharField()
    password = serializers.CharField()
