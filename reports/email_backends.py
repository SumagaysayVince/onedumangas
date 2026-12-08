import json
from email.utils import parseaddr
from http import HTTPStatus
from http.client import HTTPSConnection, HTTPException

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.mail.backends.base import BaseEmailBackend
from django.core.validators import validate_email


def brevo_address(value):
    name, email = parseaddr(value)
    return {'email': email, 'name': name} if name else {'email': email}


class BrevoEmailBackend(BaseEmailBackend):
    @property
    def is_configured(self):
        try:
            validate_email(parseaddr(settings.DEFAULT_FROM_EMAIL)[1])
        except ValidationError:
            return False
        return bool(settings.BREVO_API_KEY)

    def send_messages(self, email_messages):
        sent = 0
        for message in email_messages or ():
            if not message.recipients():
                continue
            try:
                self.send_message(message)
            except OSError:
                if not self.fail_silently:
                    raise
            else:
                sent += 1
        return sent

    def send_message(self, message):
        if not self.is_configured:
            raise OSError('Brevo requires an API key and a verified sender address.')

        html = next((content for content, mimetype in getattr(message, 'alternatives', ())
                     if mimetype == 'text/html'), None)
        if html is None and message.content_subtype == 'html':
            html = message.body
        payload = {
            'sender': brevo_address(message.from_email),
            'to': [brevo_address(address) for address in message.to],
            'subject': message.subject,
        }
        if html is None:
            payload['textContent'] = message.body
        else:
            payload['htmlContent'] = html
        for field in ('cc', 'bcc'):
            addresses = getattr(message, field)
            if addresses:
                payload[field] = [brevo_address(address) for address in addresses]
        if message.reply_to:
            payload['replyTo'] = brevo_address(message.reply_to[0])

        connection = HTTPSConnection('api.brevo.com', timeout=settings.EMAIL_TIMEOUT)
        try:
            connection.request('POST', '/v3/smtp/email', json.dumps(payload).encode('utf-8'), {
                'api-key': settings.BREVO_API_KEY,
                'Content-Type': 'application/json',
                'Accept': 'application/json',
            })
            with connection.getresponse() as response:
                status = response.status
        except (OSError, HTTPException):
            raise OSError('Could not reach the Brevo email API.') from None
        finally:
            connection.close()

        if status != HTTPStatus.CREATED:
            raise OSError(f'Brevo did not accept the email (HTTP {status}).')
