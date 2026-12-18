#!/usr/bin/env bash
# Usado pelo Render a cada publicação.
set -o errexit
pip install -r requirements.txt
python manage.py collectstatic --no-input
python manage.py migrate --no-input
python manage.py configurar_secco
# Cria o primeiro usuário a partir das variáveis DJANGO_SUPERUSER_* (ignora se já existir).
if [ -n "${DJANGO_SUPERUSER_USERNAME:-}" ]; then
  python manage.py createsuperuser --no-input || true
fi
