# ERP Fiscal

Sistema próprio de gestão para importadora: emissão de NF-e, importação (DI/DUIMP),
estoque, financeiro e câmbio. O cálculo de impostos é feito aqui; a assinatura e a
transmissão à SEFAZ passam por uma API de emissão (Focus NFe).

## Usar no computador (Windows)

1. Instale o Python 3.13 (https://www.python.org/downloads/), marcando "Add python.exe to PATH".
2. Baixe este repositório numa pasta (ex.: `D:\Claude\erp-fiscal`).
3. Dê dois cliques em `instalar.bat`. Ele instala os componentes, cria o banco, cadastra a
   Secco e pede para você criar o seu usuário e senha. No fim cria o atalho **ERP Fiscal** na
   Área de Trabalho.
4. Abra o arquivo `.env` da pasta no Bloco de Notas e cole o token da Focus NFe em
   `FOCUS_NFE_TOKEN=`.
5. Para usar, clique no atalho **ERP Fiscal**. Abre uma janela preta (deixe aberta) e o
   navegador em http://127.0.0.1:8000/admin/. Para desligar, feche a janela.

Cópia de segurança: toda vez que o sistema abre (e uma vez por dia, se ficar ligado), o banco
é copiado para a pasta `ERP_PASTA_BACKUP` do `.env`. Se houver Dropbox no computador, a
instalação já aponta para `Dropbox\ERP Fiscal - backups`. Ficam as 60 cópias mais novas.
Cópia na hora: `.venv\Scripts\python manage.py backup_banco`.

Para pegar a versão nova do sistema: `atualizar.bat` (faz cópia de segurança antes).

## Rodar para desenvolvimento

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
| `ERP_PASTA_DADOS` | Pasta do banco SQLite no computador (padrão: a pasta do sistema) |
| `ERP_PASTA_BACKUP` | Pasta das cópias de segurança (padrão: `backups` dentro da pasta de dados) |
| `ERP_BACKUPS_MANTIDOS` | Quantas cópias guardar (padrão 60) |
| `ERP_PORTA` | Porta local (padrão 8000) |

No computador essas variáveis ficam no arquivo `.env` (criado pelo `instalar.bat`), que
não vai para o GitHub.

## Publicar na nuvem (Render), se um dia sair do computador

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
- `fiscal/sinais.py`: avisa os outros módulos quando uma nota é autorizada ou cancelada.
- `vendas/`: pedidos de venda (orçamento, aprovado, faturado). A ação "Gerar NF-e" cria a nota
  já calculada, com o frete rateado entre os itens; depois é só conferir e transmitir.
- `estoque/`: movimentos e posição de estoque com custo médio. Nota autorizada movimenta sozinha
  (importação entra, venda sai) e nota cancelada estorna. Saldo inicial: lance um ajuste.
  Custo de entrada da importação = produto + II + despesas aduaneiras + frete + seguro - desconto
  (IPI, PIS, COFINS e ICMS ficam fora por serem recuperáveis; confirmar com o contador).
- `financeiro/`: contas a receber e a pagar. Nota de venda autorizada gera as parcelas pela
  condição de pagamento do pedido (ex.: 30/60/90); cancelamento cancela as parcelas em aberto.
- `core/`: instalação no computador, cópia de segurança e primeiro acesso.

Notas trazidas do sistema anterior pelo `importar_xml_nfe` não mexem em estoque nem no financeiro.

## Transição

O sistema emite numa série própria (padrão 2), separada da série usada no sistema
anterior. Os dois podem rodar em paralelo até a conferência terminar.
