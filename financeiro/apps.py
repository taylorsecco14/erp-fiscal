from django.apps import AppConfig


class FinanceiroConfig(AppConfig):
    name = "financeiro"

    def ready(self):
        from fiscal.sinais import nota_autorizada, nota_cancelada

        from . import servicos

        nota_autorizada.connect(servicos.ao_autorizar, dispatch_uid="financeiro_autorizada")
        nota_cancelada.connect(servicos.ao_cancelar, dispatch_uid="financeiro_cancelada")
