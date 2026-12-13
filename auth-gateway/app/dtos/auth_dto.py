from typing import Literal
from uuid import UUID

from pydantic import BaseModel, EmailStr, Field


class SignupRequest(BaseModel):
    username: str = Field(
        ..., min_length=1, max_length=255,
        description="Unique login name for the new account",
        examples=["jane.doe"],
    )
    password: str = Field(
        ..., min_length=8, max_length=1024,
        description="Plain-text password (hashed server-side)",
        examples=["P@ssw0rd123!"],
    )
    email: EmailStr = Field(
        ...,
        description="Primary email address; normalized to lowercase",
        examples=["jane@example.com"],
    )


class LoginRequest(BaseModel):
    email: str = Field(
        ...,
        description="Account email address",
        examples=["jane@example.com"],
    )
    password: str = Field(
        ...,
        description="Account password",
        examples=["P@ssw0rd123!"],
    )


class WorkflowAccessItem(BaseModel):
    workflow_id: str = Field(
        ...,
        description="Workflow identifier from the builder/RBAC system",
        examples=["wf_01HZZZZZZZZZZZZZZZZZZZZZZZ"],
    )
    workflow_name: str = Field(
        default="",
        description="Human-readable workflow label",
        examples=["Support triage"],
    )
    access_level: str = Field(
        ...,
        description="RBAC level for this workflow (e.g. viewer, editor, admin)",
        examples=["editor"],
    )


class TokenUser(BaseModel):
    id: UUID = Field(..., description="User ID from the JWT subject claim")
    username: str = Field(..., description="Username from profile metadata", examples=["jane.doe"])
    email: str = Field(..., description="Email on the account", examples=["jane@example.com"])
    platform_role: str | None = Field(
        default=None,
        description="Platform-wide role if assigned (e.g. admin, member)",
        examples=["admin"],
    )
    workflow_access: list[WorkflowAccessItem] = Field(
        default_factory=list,
        description="Per-workflow permissions embedded in the token payload",
    )
    display_name: str = Field(default="", description="Optional display name for UI", examples=["Jane Doe"])
    avatar_url: str = Field(default="", description="Public URL for the user's avatar image")


class LoginResponse(BaseModel):
    access_token: str = Field(
        ...,
        description="JWT access token (Bearer)",
        examples=["eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9..."],
    )
    token_type: str = Field(default="bearer", description="OAuth2 token type", examples=["bearer"])
    user: TokenUser = Field(..., description="Resolved user profile after login")


class TwoFactorChallengeResponse(BaseModel):
    requires_2fa: Literal[True] = Field(
        default=True,
        description="Always true; indicates that login requires a second authentication step",
    )
    challenge_token: str = Field(
        ...,
        description="Short-lived token used to complete the 2FA verification step",
    )


class MeResponse(BaseModel):
    access_token: str | None = Field(
        default=None,
        description="Refreshed JWT when using real auth provider; null in mock mode",
    )
    user: TokenUser = Field(..., description="Current user resolved from token and database")


class ErrorDetail(BaseModel):
    detail: str = Field(
        ...,
        description="Human-readable error message",
        examples=["Invalid credentials"],
    )


# --- Password management ---


class ChangePasswordRequest(BaseModel):
    old_password: str = Field(
        ..., min_length=1,
        description="Current account password for verification",
        examples=["OldP@ss123!"],
    )
    new_password: str = Field(
        ..., min_length=8, max_length=1024,
        description="Replacement password",
        examples=["NewP@ss456!"],
    )


class ForgotPasswordRequest(BaseModel):
    email: EmailStr = Field(
        ...,
        description="Email to send the password-reset link to",
        examples=["jane@example.com"],
    )


class ResetPasswordRequest(BaseModel):
    token: str = Field(
        ..., min_length=1,
        description="Password-reset token from the email link",
    )
    new_password: str = Field(
        ..., min_length=8, max_length=1024,
        description="New password to set after reset",
        examples=["NewP@ss456!"],
    )


# --- Two-factor authentication (TOTP) ---


class TwoFactorSetupResponse(BaseModel):
    qr_code_uri: str = Field(
        ...,
        description="otpauth:// URI for authenticator apps",
        examples=["otpauth://totp/OmenFlow:jane@example.com?secret=BASE32SECRET&issuer=OmenFlow"],
    )
    secret: str = Field(
        ...,
        description="Base32-encoded TOTP secret (sensitive — store securely)",
    )
    recovery_codes: list[str] = Field(
        ...,
        description="One-time backup recovery codes",
        examples=[["ABCD-EFGH", "IJKL-MNOP", "QRST-UVWX"]],
    )


class TwoFactorVerifyRequest(BaseModel):
    code: str = Field(
        ..., min_length=6, max_length=6,
        description="6-digit TOTP code from the authenticator app",
        examples=["123456"],
    )


class TwoFactorLoginVerifyRequest(BaseModel):
    challenge_token: str = Field(
        ..., min_length=1,
        description="Challenge token received from the login endpoint",
    )
    code: str = Field(
        ..., min_length=1, max_length=20,
        description="TOTP code or recovery code",
        examples=["123456"],
    )


class UpdateProfileRequest(BaseModel):
    display_name: str | None = Field(
        None, max_length=100,
        description="New display name (null to leave unchanged)",
        examples=["Jane Doe"],
    )
    avatar_url: str | None = Field(
        None, max_length=2048,
        description="New public avatar URL (null to leave unchanged)",
    )


class TwoFactorDisableRequest(BaseModel):
    password: str = Field(
        ..., min_length=1,
        description="Current password to confirm the sensitive action",
        examples=["P@ssw0rd123!"],
    )


class TwoFactorStatusResponse(BaseModel):
    enabled: bool = Field(..., description="Whether TOTP 2FA is active for this user")
    recovery_codes_remaining: int = Field(
        default=0,
        description="Number of unused recovery codes",
        examples=[8],
    )


class TwoFactorRegenerateCodesResponse(BaseModel):
    recovery_codes: list[str] = Field(
        ...,
        description="Newly generated recovery codes (previous codes are invalidated)",
        examples=[["ABCD-EFGH", "IJKL-MNOP", "QRST-UVWX"]],
    )


# --- Generic response helpers ---


class MessageResponse(BaseModel):
    """Generic single-message response used by password and 2FA endpoints."""
    detail: str = Field(
        ...,
        description="Human-readable result message",
        examples=["Operation completed successfully"],
    )


class NewSignInResponse(MessageResponse):
    """After a change that ends every sign-in of the person."""
    access_token: str = Field(
        ...,
        description="Takes the place of the token this call was made with, which no longer counts",
    )


class ProfileUpdateResponse(BaseModel):
    detail: str = Field(..., description="Result message", examples=["Profile updated"])
    display_name: str = Field(..., description="Updated display name", examples=["Jane Doe"])
    avatar_url: str = Field(..., description="Updated avatar URL")


class AvatarUploadResponse(BaseModel):
    avatar_url: str = Field(..., description="Public URL of the uploaded avatar image")


class AdminPasswordResetResponse(BaseModel):
    detail: str = Field(..., description="Result message", examples=["Recovery email sent"])
    email: str = Field(..., description="Email address the recovery was sent to", examples=["jane@example.com"])


class AdminMfaResetResponse(BaseModel):
    detail: str = Field(..., description="Result message", examples=["MFA has been reset"])
    email: str = Field(..., description="Email of the user whose MFA was reset", examples=["jane@example.com"])
