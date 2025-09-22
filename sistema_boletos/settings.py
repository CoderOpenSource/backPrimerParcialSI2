"""
Django settings for sistema_boletos project.
"""

from pathlib import Path
from datetime import timedelta

from decouple import config
import cloudinary
import os

BASE_DIR = Path(__file__).resolve().parent.parent

# 📂 Carpeta donde guardas tus datasets de entrada (Excel/CSV)
AI_DATA_DIR = BASE_DIR / "ai" / "data"

# 📂 Carpeta donde se guardarán los modelos entrenados (JSON, joblib, etc.)
AI_MODELS_DIR = BASE_DIR / "ai_models"
AI_MODELS_DIR.mkdir(parents=True, exist_ok=True)  # crea la carpeta si no existe

# Quick-start development settings - unsuitable for production
SECRET_KEY = config('SECRET_KEY', default='unsafe-secret-key')
DEBUG = config('DEBUG', default=False, cast=bool)

# 👇 Hosts permitidos (SOLO nombre/IP, sin http:// ni puertos)
if DEBUG:
    ALLOWED_HOSTS = [
        "localhost",
        "127.0.0.1",
        "10.0.2.2",   # emulador Android hacia el host
        "[::1]",
        # agrega aquí la IP LAN de tu PC si pruebas desde un móvil real, ej:
        # "192.168.1.50",
    ]
else:
    ALLOWED_HOSTS = ["tu-dominio.com"]

# CORS (afecta apps web en navegador; Flutter móvil no lo necesita)
CORS_ALLOWED_ORIGINS = [
    "http://localhost:5173",
    "http://localhost:5174",
    # si sirves tu front web desde el host accesible por el emulador:
    # "http://10.0.2.2:5173",
]
CORS_ALLOW_CREDENTIALS = True  # con JWT no hace falta cookies, pero no molesta

# CSRF solo aplica si usas sesión/cookies en vistas; para API JWT no es necesario.
CSRF_TRUSTED_ORIGINS = [
    "http://localhost:5173",
    # "http://10.0.2.2:5173",  # descomenta si tu front web usa ese host
]

# Application definition
INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'cloudinary_storage',
    'django.contrib.staticfiles',
    'cloudinary',
    'rest_framework',
    'django_filters',
    'corsheaders',
    'accounts',
    'estructura',
    'comunicacion',
    'finanzas',
    'reports'
]

# --- OpenAI ---
OPENAI_API_KEY = config("OPENAI_API_KEY", default="")
OPENAI_MODEL   = config("OPENAI_MODEL", default="gpt-4o-mini")

CLOUDINARY_STORAGE = {
    'CLOUD_NAME':  config('CLOUDINARY_CLOUD_NAME'),
    'API_KEY':     config('CLOUDINARY_API_KEY'),
    'API_SECRET':  config('CLOUDINARY_API_SECRET'),
}
cloudinary.config(
    cloud_name=CLOUDINARY_STORAGE['CLOUD_NAME'],
    api_key=CLOUDINARY_STORAGE['API_KEY'],
    api_secret=CLOUDINARY_STORAGE['API_SECRET'],
    secure=True,
)

# --- Brevo ---
BREVO = {
    "API_KEY": config("BREVO_API_KEY"),
    "SENDER_NAME": config("BREVO_SENDER_NAME"),
    "SENDER_EMAIL": config("BREVO_SENDER_EMAIL"),
}

DEFAULT_FILE_STORAGE = 'cloudinary_storage.storage.MediaCloudinaryStorage'
MEDIA_URL = '/media/'

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'corsheaders.middleware.CorsMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
    "accounts.middleware.DBAuditContextMiddleware",
    'accounts.middleware.PasswordExpiryEnforcer'
]

ROOT_URLCONF = 'sistema_boletos.urls'

# DRF
REST_FRAMEWORK = {
    'DEFAULT_AUTHENTICATION_CLASSES': (
        'rest_framework_simplejwt.authentication.JWTAuthentication',
    ),
    'DEFAULT_PERMISSION_CLASSES': (
        'rest_framework.permissions.IsAuthenticated',
    ),
    'DEFAULT_FILTER_BACKENDS': (
        'django_filters.rest_framework.DjangoFilterBackend',
    ),
    'DEFAULT_PAGINATION_CLASS': 'rest_framework.pagination.PageNumberPagination',
    'PAGE_SIZE': 10,
}

ACCESS_TOKEN_MINUTES = config('ACCESS_TOKEN_MINUTES', cast=int, default=60)
REFRESH_TOKEN_DAYS   = config('REFRESH_TOKEN_DAYS',   cast=int, default=30)

SIMPLE_JWT = {
    'ACCESS_TOKEN_LIFETIME': timedelta(minutes=ACCESS_TOKEN_MINUTES),
    'REFRESH_TOKEN_LIFETIME': timedelta(days=REFRESH_TOKEN_DAYS),
    'ROTATE_REFRESH_TOKENS': True,
    'BLACKLIST_AFTER_ROTATION': True,
    'AUTH_HEADER_TYPES': ('Bearer',),
}

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
            ],
        },
    },
]

WSGI_APPLICATION = 'sistema_boletos.wsgi.application'

# Database
DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.postgresql',
        'NAME': config('DB_NAME', default='sistema_boletos'),
        'USER': config('DB_USER', default='mosito'),
        'PASSWORD': config('DB_PASS', default='1000'),
        'HOST': config('DB_HOST', default='127.0.0.1'),
        'PORT': config('DB_PORT', default='5432'),
    }
}

# Password validation
AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator'},
    {'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator'},
    {'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'},
    {'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator'},
]

# Internationalization
LANGUAGE_CODE = 'es'
TIME_ZONE = 'America/La_Paz'
USE_I18N = True
USE_TZ = True

# Static files
STATIC_URL = 'static/'

# Default primary key field type
DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

AUTH_USER_MODEL = 'accounts.User'
PASSWORD_MAX_AGE_DAYS = 90
REQUIRE_FIRST_LOGIN_CHANGE = False

FCM_PROJECT_ID = "mecanomobile-76f54"
FCM_SERVICE_ACCOUNT_FILE = BASE_DIR / "secrets" / "mecanomobile-76f54-firebase-adminsdk-561m6-94bcd0bd31.json"

# settings.py
import os

LOG_LEVEL = os.getenv("DJANGO_LOG_LEVEL", "DEBUG")

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "simple": {"format": "[%(asctime)s] %(levelname)s %(name)s: %(message)s"},
    },
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
            "formatter": "simple",
        },
    },
    "root": {"handlers": ["console"], "level": LOG_LEVEL},
}
