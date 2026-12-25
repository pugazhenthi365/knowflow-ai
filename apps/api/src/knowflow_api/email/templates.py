"""Transactional email content. All user-supplied values are HTML-escaped."""

from __future__ import annotations

from html import escape

from knowflow_api.email.mailer import OutgoingEmail


def _html(title: str, intro: str, button_label: str, url: str, footer: str) -> str:
    body_style = "font-family:Arial,sans-serif;color:#0f172a;max-width:560px;margin:0 auto;padding:24px"
    button_style = "background:#4338ca;color:#fff;padding:10px 18px;border-radius:6px;text-decoration:none"
    return f"""<!doctype html>
<html><body style="{body_style}">
<h2 style="color:#4338ca;margin:0 0 16px">KnowFlow AI</h2>
<h3 style="margin:0 0 12px">{escape(title)}</h3>
<p>{escape(intro)}</p>
<p style="margin:24px 0">
  <a href="{escape(url, quote=True)}" style="{button_style}">{escape(button_label)}</a>
</p>
<p style="font-size:13px;color:#475569">
  If the button does not work, copy this link into your browser:<br>{escape(url)}
</p>
<p style="font-size:13px;color:#475569">{escape(footer)}</p>
</body></html>"""


def verify_email(to: str, display_name: str, url: str) -> OutgoingEmail:
    intro = f"Hi {display_name}, please confirm that this is your email address."
    footer = "The link expires in 24 hours. If you did not create a KnowFlow AI account, ignore this email."
    return OutgoingEmail(
        to=to,
        subject="Verify your email for KnowFlow AI",
        text=f"{intro}\n\nVerify your email: {url}\n\n{footer}\n",
        html=_html("Verify your email", intro, "Verify email", url, footer),
    )


def password_reset(to: str, url: str) -> OutgoingEmail:
    intro = "We received a request to reset your KnowFlow AI password."
    footer = "The link expires in 1 hour and works once. If you did not ask for this, ignore this email."
    return OutgoingEmail(
        to=to,
        subject="Reset your KnowFlow AI password",
        text=f"{intro}\n\nReset your password: {url}\n\n{footer}\n",
        html=_html("Reset your password", intro, "Choose a new password", url, footer),
    )


def account_exists(to: str, login_url: str, reset_url: str) -> OutgoingEmail:
    """Sent when someone tries to register an email that already has an account."""
    intro = (
        "Someone tried to create a KnowFlow AI account with this email address, but you already "
        "have one. You can sign in, or reset your password if you have forgotten it."
    )
    footer = f"Forgot your password? {reset_url}"
    return OutgoingEmail(
        to=to,
        subject="You already have a KnowFlow AI account",
        text=f"{intro}\n\nSign in: {login_url}\n{footer}\n",
        html=_html("You already have an account", intro, "Sign in", login_url, footer),
    )


def invitation(to: str, inviter: str, workspace: str, role: str, url: str) -> OutgoingEmail:
    intro = f"{inviter} invited you to join the workspace \u201c{workspace}\u201d on KnowFlow AI as {role}."
    footer = (
        "Sign in (or create an account) with this email address and verify it to accept. "
        "The invitation expires in 7 days."
    )
    return OutgoingEmail(
        to=to,
        subject=f"You're invited to {workspace} on KnowFlow AI",
        text=f"{intro}\n\nView invitation: {url}\n\n{footer}\n",
        html=_html("You have been invited", intro, "View invitation", url, footer),
    )
