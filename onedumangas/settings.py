import os
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

BASE_DIR = Path(__file__).resolve().parent.parent


def load_env_file(path):
    if not path.exists():
        return
    override = os.environ.get('DJANGO_DOTENV_OVERRIDE', 'true').strip().lower()
    override_existing = override in ('1', 'true', 'yes', 'on')
    for raw_line in path.read_text(encoding='utf-8').splitlines():
        line = raw_line.strip()
        if not line or line.startswith('#') or '=' not in line:
            continue
        key, value = line.split('=', 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if override_existing:
            os.environ[key] = value
        else:
            os.environ.setdefault(key, value)


load_env_file(BASE_DIR / '.env')


def env_bool(name, default=False):
    value = os.environ.get(name)
    if value is None:
        return default
    return value.strip().lower() in ('1', 'true', 'yes', 'on')


def env_list(name, default=''):
    value = os.environ.get(name, default)
    return [item.strip() for item in value.split(',') if item.strip()]


def postgres_config_from_url(database_url):
    parsed = urlparse(database_url)
    query = parse_qs(parsed.query)
    options = {}

    sslmode = query.get('sslmode', ['require'])[0]
    if sslmode:
        options['sslmode'] = sslmode

    config = {
        'ENGINE': 'django.db.backends.postgresql',
        'NAME': parsed.path.lstrip('/') or 'postgres',
        'USER': unquote(parsed.username or ''),
        'PASSWORD': unquote(parsed.password or ''),
        'HOST': parsed.hostname or '',
        'PORT': str(parsed.port or '5432'),
    }

    if options:
        config['OPTIONS'] = options

    return config

SECRET_KEY = os.environ.get(
    'SECRET_KEY',
    'django-insecure-one-dumangas-capstone-2025-change-in-production'
)

DEBUG = env_bool('DEBUG', True)

# LGU staff use the custom dashboard. The maintenance interface is opt-in in production.
ENABLE_DJANGO_ADMIN = env_bool('ENABLE_DJANGO_ADMIN', DEBUG)

ALLOWED_HOSTS = env_list('ALLOWED_HOSTS', os.environ.get('RENDER_EXTERNAL_HOSTNAME') or '*')
CSRF_TRUSTED_ORIGINS = env_list('CSRF_TRUSTED_ORIGINS', os.environ.get('RENDER_EXTERNAL_URL', ''))

INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'reports',
]

USE_SUPABASE_STORAGE = env_bool('USE_SUPABASE_STORAGE')

if USE_SUPABASE_STORAGE:
    INSTALLED_APPS.append('storages')

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.locale.LocaleMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]

if not DEBUG:
    MIDDLEWARE.insert(1, 'whitenoise.middleware.WhiteNoiseMiddleware')

ROOT_URLCONF = 'onedumangas.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [BASE_DIR / 'templates'],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.debug',
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
                'reports.context_processors.localized_ui_text',
                'reports.context_processors.staff_report_notifications',
            ],
        },
    },
]

WSGI_APPLICATION = 'onedumangas.wsgi.application'

# Local development defaults to SQLite so the app can boot without a database server.
# Set DATABASE_URL or DB_ENGINE=postgres in deployment when using Supabase/Neon.
# Set DB_ENGINE=mysql in .env when you want to use MySQL/MariaDB instead.
DB_ENGINE = os.environ.get('DB_ENGINE', 'sqlite').strip().lower()
DATABASE_URL = os.environ.get('DATABASE_URL', '').strip()

if DATABASE_URL:
    DATABASES = {
        'default': postgres_config_from_url(DATABASE_URL)
    }
elif DB_ENGINE in ('postgres', 'postgresql', 'supabase'):
    postgres_options = {}
    db_sslmode = os.environ.get('DB_SSLMODE', 'require').strip()
    if db_sslmode:
        postgres_options['sslmode'] = db_sslmode

    DATABASES = {
        'default': {
            'ENGINE': 'django.db.backends.postgresql',
            'NAME': os.environ.get('DB_NAME', 'postgres'),
            'USER': os.environ.get('DB_USER', 'postgres'),
            'PASSWORD': os.environ.get('DB_PASSWORD', ''),
            'HOST': os.environ.get('DB_HOST', '127.0.0.1'),
            'PORT': os.environ.get('DB_PORT', '5432'),
            'OPTIONS': postgres_options,
        }
    }
elif DB_ENGINE in ('mysql', 'mariadb'):
    DATABASES = {
        'default': {
            'ENGINE': 'django.db.backends.mysql',
            'NAME': os.environ.get('DB_NAME', 'onedumangas'),
            'USER': os.environ.get('DB_USER', 'root'),
            'PASSWORD': os.environ.get('DB_PASSWORD', ''),
            'HOST': os.environ.get('DB_HOST', '127.0.0.1'),
            'PORT': os.environ.get('DB_PORT', '3306'),
            'OPTIONS': {'charset': 'utf8mb4'},
        }
    }
else:
    DATABASES = {
        'default': {
            'ENGINE': 'django.db.backends.sqlite3',
            'NAME': BASE_DIR / os.environ.get('SQLITE_NAME', 'db.sqlite3'),
        }
    }

AUTH_USER_MODEL = 'reports.User'

AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator'},
    {'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator'},
    {'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'},
    {'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator'},
]

LOGIN_URL          = '/login/'
LOGIN_REDIRECT_URL = '/'
LOGOUT_REDIRECT_URL = '/'

LANGUAGE_CODE = 'en-us'
LANGUAGES = [
    ('en-us', 'English'),
    ('fil', 'Filipino'),
    ('hil', 'Hiligaynon'),
]
LANGUAGE_COOKIE_AGE = 60 * 60 * 24 * 365
LANGUAGE_COOKIE_HTTPONLY = True
LANGUAGE_COOKIE_SAMESITE = 'Lax'
TIME_ZONE     = 'Asia/Manila'
USE_I18N      = True
USE_TZ        = True

STATIC_URL       = '/static/'
STATIC_ROOT      = BASE_DIR / 'staticfiles'
MEDIA_URL        = '/media/'
MEDIA_ROOT       = BASE_DIR / 'media'

STORAGES = {
    'default': {
        'BACKEND': 'django.core.files.storage.FileSystemStorage',
    },
    'staticfiles': {
        'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage',
    },
}

if USE_SUPABASE_STORAGE:
    SUPABASE_PROJECT_REF = os.environ.get('SUPABASE_PROJECT_REF', '').strip()
    SUPABASE_STORAGE_BUCKET = os.environ.get('SUPABASE_STORAGE_BUCKET', 'media').strip()
    SUPABASE_STORAGE_REGION = os.environ.get('SUPABASE_STORAGE_REGION', 'ap-northeast-1').strip()
    SUPABASE_S3_ENDPOINT_URL = os.environ.get(
        'SUPABASE_S3_ENDPOINT_URL',
        f'https://{SUPABASE_PROJECT_REF}.storage.supabase.co/storage/v1/s3'
    ).strip()
    SUPABASE_PUBLIC_MEDIA_DOMAIN = os.environ.get(
        'SUPABASE_PUBLIC_MEDIA_DOMAIN',
        f'{SUPABASE_PROJECT_REF}.supabase.co/storage/v1/object/public/{SUPABASE_STORAGE_BUCKET}'
    ).strip()

    MEDIA_URL = f'https://{SUPABASE_PUBLIC_MEDIA_DOMAIN}/'
    AWS_ACCESS_KEY_ID = os.environ.get('SUPABASE_STORAGE_ACCESS_KEY_ID', '').strip()
    AWS_SECRET_ACCESS_KEY = os.environ.get('SUPABASE_STORAGE_SECRET_ACCESS_KEY', '').strip()
    AWS_STORAGE_BUCKET_NAME = SUPABASE_STORAGE_BUCKET
    AWS_S3_ENDPOINT_URL = SUPABASE_S3_ENDPOINT_URL
    AWS_S3_REGION_NAME = SUPABASE_STORAGE_REGION
    AWS_S3_ADDRESSING_STYLE = 'path'
    AWS_S3_SIGNATURE_VERSION = 's3v4'
    AWS_S3_CUSTOM_DOMAIN = SUPABASE_PUBLIC_MEDIA_DOMAIN
    AWS_S3_FILE_OVERWRITE = False
    AWS_QUERYSTRING_AUTH = False
    AWS_DEFAULT_ACL = None
    AWS_S3_OBJECT_PARAMETERS = {
        'CacheControl': 'max-age=86400',
    }

    STORAGES['default'] = {
        'BACKEND': 'storages.backends.s3.S3Storage',
        'OPTIONS': {
            'access_key': AWS_ACCESS_KEY_ID,
            'secret_key': AWS_SECRET_ACCESS_KEY,
            'bucket_name': AWS_STORAGE_BUCKET_NAME,
            'endpoint_url': AWS_S3_ENDPOINT_URL,
            'region_name': AWS_S3_REGION_NAME,
            'addressing_style': AWS_S3_ADDRESSING_STYLE,
            'signature_version': AWS_S3_SIGNATURE_VERSION,
            'custom_domain': AWS_S3_CUSTOM_DOMAIN,
            'file_overwrite': AWS_S3_FILE_OVERWRITE,
            'querystring_auth': AWS_QUERYSTRING_AUTH,
            'default_acl': AWS_DEFAULT_ACL,
            'object_parameters': AWS_S3_OBJECT_PARAMETERS,
        },
    }

DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

BREVO_API_KEY = os.environ.get('BREVO_API_KEY', '').strip()
EMAIL_BACKEND = os.environ.get('EMAIL_BACKEND', 'django.core.mail.backends.console.EmailBackend')
EMAIL_HOST = os.environ.get('EMAIL_HOST', 'smtp.gmail.com')
EMAIL_PORT = int(os.environ.get('EMAIL_PORT', '587'))
EMAIL_USE_TLS = env_bool('EMAIL_USE_TLS', True)
EMAIL_TIMEOUT = int(os.environ.get('EMAIL_TIMEOUT', '10'))
EMAIL_HOST_USER = os.environ.get('EMAIL_HOST_USER', '')
EMAIL_HOST_PASSWORD = os.environ.get('EMAIL_HOST_PASSWORD', '')
DEFAULT_FROM_EMAIL = os.environ.get(
    'DEFAULT_FROM_EMAIL',
    '' if EMAIL_BACKEND == 'reports.email_backends.BrevoEmailBackend'
    else EMAIL_HOST_USER or 'One Dumangas LGU <no-reply@onedumangas.local>',
).strip()
SITE_URL = os.environ.get('SITE_URL', os.environ.get('RENDER_EXTERNAL_URL') or 'http://127.0.0.1:8000')
PASSWORD_RESET_TIMEOUT = 3600
REPORT_PENDING_REMINDER_HOURS = int(os.environ.get('REPORT_PENDING_REMINDER_HOURS', '24'))
REPORT_PENDING_ESCALATION_HOURS = int(os.environ.get('REPORT_PENDING_ESCALATION_HOURS', '72'))
REPORT_NOTIFICATION_RETRY_MINUTES = int(os.environ.get('REPORT_NOTIFICATION_RETRY_MINUTES', '60'))

# Production security settings. Keep local development simple, and set these
# through environment variables on Render or another HTTPS host.
SECURE_SSL_REDIRECT = env_bool('SECURE_SSL_REDIRECT', not DEBUG)
SESSION_COOKIE_SECURE = env_bool('SESSION_COOKIE_SECURE', not DEBUG)
LANGUAGE_COOKIE_SECURE = SESSION_COOKIE_SECURE
CSRF_COOKIE_SECURE = env_bool('CSRF_COOKIE_SECURE', not DEBUG)
SECURE_HSTS_SECONDS = int(os.environ.get('SECURE_HSTS_SECONDS', '0'))
SECURE_HSTS_INCLUDE_SUBDOMAINS = env_bool('SECURE_HSTS_INCLUDE_SUBDOMAINS', False)
SECURE_HSTS_PRELOAD = env_bool('SECURE_HSTS_PRELOAD', False)

if env_bool('USE_X_FORWARDED_PROTO', not DEBUG):
    SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')

from django.contrib.messages import constants as msg
MESSAGE_TAGS = {msg.ERROR: 'danger'}
