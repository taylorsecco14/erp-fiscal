from django.apps import AppConfig


class EstoqueConfig(AppConfig):
    name = "estoque"

    def ready(self):
        from fiscal.sinais import nota_autorizada, nota_cancelada

        from . import servicos

        nota_autorizada.connect(servicos.ao_autorizar, dispatch_uid="estoque_autorizada")
        nota_cancelada.connect(servicos.ao_cancelar, dispatch_uid="estoque_cancelada")
