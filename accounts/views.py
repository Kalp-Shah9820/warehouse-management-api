from django.contrib.auth import authenticate
from django.contrib.auth.models import update_last_login
from django.db import IntegrityError, transaction
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.authtoken.models import Token
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.exceptions import InvalidCredentials, SelfLockout
from accounts.models import User
from accounts.permissions import IsAdmin
from accounts.serializers import (
    LoginSerializer,
    SetPasswordSerializer,
    UserCreateSerializer,
    UserSerializer,
    UserUpdateSerializer,
)


class LoginView(APIView):
    # No authentication, so an old token in the browser cannot block signing in again.
    authentication_classes = []
    permission_classes = [AllowAny]

    def post(self, request):
        serializer = LoginSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        # Returns None for a wrong password, an unknown user and an inactive user.
        user = authenticate(request, **serializer.validated_data)
        if user is None:
            raise InvalidCredentials()
        token, _ = Token.objects.get_or_create(user=user)
        update_last_login(None, user)
        return Response({"token": token.key, "user": UserSerializer(user).data})


class LogoutView(APIView):
    def post(self, request):
        request.auth.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class MeView(APIView):
    def get(self, request):
        return Response(UserSerializer(request.user).data)


class UserListView(APIView):
    permission_classes = [IsAdmin]

    def get(self, request):
        return Response(UserSerializer(User.objects.order_by("username"), many=True).data)

    def post(self, request):
        serializer = UserCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            with transaction.atomic():
                user = User.objects.create_user(**serializer.validated_data)
        except IntegrityError as error:
            # Someone else took the username after the serializer checked it.
            raise ValidationError(
                {"username": ["A user with that username already exists."]}
            ) from error
        return Response(UserSerializer(user).data, status=status.HTTP_201_CREATED)


class UserDetailView(APIView):
    permission_classes = [IsAdmin]

    @transaction.atomic
    def patch(self, request, pk):
        user = get_object_or_404(User.objects.select_for_update(), pk=pk)
        serializer = UserUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        changes = serializer.validated_data

        # ADMIN cannot be assigned here, so any role given for yourself is a demotion.
        if user == request.user and ("role" in changes or changes.get("is_active") is False):
            raise SelfLockout()

        if "role" in changes:
            user.role = changes["role"]
            # An admin who loses the role must not keep Django's own admin flags.
            user.is_staff = user.is_superuser = False
        if "is_active" in changes:
            user.is_active = changes["is_active"]
        user.save(update_fields=["role", "is_staff", "is_superuser", "is_active"])

        if not user.is_active:
            # Otherwise the old token would work again after a reactivation.
            Token.objects.filter(user=user).delete()
        return Response(UserSerializer(user).data)


class SetPasswordView(APIView):
    permission_classes = [IsAdmin]

    @transaction.atomic
    def post(self, request, pk):
        user = get_object_or_404(User.objects.select_for_update(), pk=pk)
        serializer = SetPasswordSerializer(data=request.data, context={"user": user})
        serializer.is_valid(raise_exception=True)
        user.set_password(serializer.validated_data["password"])
        user.save(update_fields=["password"])
        # Whoever was signed in with the old password has to sign in again.
        Token.objects.filter(user=user).delete()
        return Response(status=status.HTTP_204_NO_CONTENT)
