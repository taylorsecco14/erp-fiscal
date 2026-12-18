# ERP Fiscal

Sistema próprio de gestão para importadora: emissão de NF-e, importação (DI/DUIMP),
estoque, financeiro e câmbio. O cálculo de impostos é feito aqui; a assinatura e a
transmissão à SEFAZ passam por uma API de emissão (Focus NFe).

## Como rodar

```bash
python -m venv .venv
.venv/bin/pip install -r requirements.txt     # no Windows: .venv\Scripts\pip
.venv/bin/python manage.py migrate
.venv/bin/python manage.py configurar_secco   # empresa, alíquotas e operações fiscais
.venv/bin/python manage.py createsuperuser
.venv/bin/python manage.py runserver
```

Depois abra http://localhost:8000/admin.

Para trazer clientes, produtos e o histórico do sistema anterior, exporte os XMLs
das notas autorizadas (pode ser um .zip) e rode:

```bash
.venv/bin/python manage.py importar_xml_nfe pasta_ou_arquivo.zip
```

Rodar de novo com os mesmos arquivos não duplica nada.

Variáveis de ambiente (nunca colocar no código):

| Variável | Para que serve |
| --- | --- |
| `DJANGO_SECRET_KEY` | Chave do Django em produção |
| `DJANGO_DEBUG` | `0` em produção |
| `DJANGO_ALLOWED_HOSTS` | Domínios permitidos, separados por vírgula |
| `DATABASE_URL` | PostgreSQL em produção (sem ela, usa SQLite local) |
| `FOCUS_NFE_TOKEN` | Token da API de emissão |
| `FOCUS_NFE_AMBIENTE` | `homologacao` (padrão) ou `producao` |

## Publicar na nuvem (Render)

1. Crie uma conta em https://render.com e conecte o GitHub.
2. New > Blueprint > escolha este repositório. O `render.yaml` cria o banco e o sistema.
3. Preencha as variáveis pedidas: `FOCUS_NFE_TOKEN` e o usuário de acesso
   (`DJANGO_SUPERUSER_USERNAME`, `DJANGO_SUPERUSER_EMAIL`, `DJANGO_SUPERUSER_PASSWORD`).
4. Abra o endereço que o Render mostrar e entre em `/admin`.

O sistema começa em homologação (`FOCUS_NFE_AMBIENTE=homologacao`). Só troque para
`producao` depois da conferência com o contador.

## Testes

```bash
.venv/bin/python manage.py test
```

Os testes do motor fiscal (`fiscal/tests`) comparam o cálculo com notas reais já
autorizadas pela SEFAZ: venda em SC (5102), interestadual (6102), não contribuinte
com DIFAL (6108) e importação (3102, 56 itens).

## Estrutura

- `fiscal/motor.py`: cálculo dos impostos em Python puro (ICMS, IPI, PIS, COFINS, IBS, CBS, DIFAL, crédito presumido, importação).
- `fiscal/servicos.py`: liga o banco ao motor.
- `fiscal/focus.py`: monta o JSON da nota e conversa com a API de emissão (enviar, consultar, cancelar, carta de correção).
- `fiscal/importar_nfe.py`: importa XMLs de notas autorizadas (migração e histórico).
- `cadastros/`: empresas emitentes, clientes/fornecedores e produtos.
- `fiscal/`: operações fiscais, alíquotas por UF, notas e itens.

## Transição

O sistema emite numa série própria (padrão 2), separada da série usada no sistema
anterior. Os dois podem rodar em paralelo até a conferência terminar.
