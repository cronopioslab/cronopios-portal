"""Tests del tablero «Métricas»: KPI, semáforo por tarjeta, embudo, canales, páginas,
experimentos, selector de período, vista del cliente y aislamiento entre clientes."""

import datetime as dt

from django.test import RequestFactory, TestCase
from django.utils import timezone

from apps.accounts.models import User
from apps.indicadores import panel as pn
from apps.indicadores import servicios
from apps.indicadores.models import ConexionMetricas, ConfigSemaforo, Experimento, Indicador, MetricaDiaria
from apps.members.models import OrgMembership, WorkspaceMembership
from apps.organizations.models import Organization
from apps.workspaces.models import Workspace

HOY = dt.date(2026, 11, 29)
G, S = "ga4", "search_console"


class Base(TestCase):
    def setUp(self):
        self.org = Organization.objects.create(name="Cronopios")
        self.ws = Workspace.objects.create(organization=self.org, name="Cliente A")
        self.ws_b = Workspace.objects.create(organization=self.org, name="Cliente B")
        self.owner = User.objects.create_user(email="owner@example.com", password="x", tos_accepted_at=timezone.now())
        OrgMembership.objects.create(user=self.owner, organization=self.org, org_role="owner")
        for ws in (self.ws, self.ws_b):
            WorkspaceMembership.objects.create(user=self.owner, workspace=ws, workspace_role="owner")
        self.con = self.conectar(self.ws, eventos=["cta", "formulario", "lead"])

    def conectar(self, ws, eventos=()):
        return ConexionMetricas.objects.create(
            workspace=ws,
            activo=True,
            ga4_cuenta_id="ca_1",
            gsc_cuenta_id="ca_2",
            ga4_propiedad="123",
            gsc_sitio="sc-domain:ejemplo.test",
            eventos_clave=list(eventos),
        )

    def poner(self, ws, fuente, metrica, valor_actual, valor_previo, n=28, dimension="", fin=None):
        """Un valor por día: ``valor_actual`` en los últimos n días y ``valor_previo`` en los n anteriores."""
        fin = fin or (HOY - dt.timedelta(days=1 if fuente == G else 3))
        filas = []
        for i in range(2 * n):
            v = valor_actual if i < n else valor_previo
            if v is None:
                continue
            filas.append(
                MetricaDiaria(
                    workspace=ws,
                    fuente=fuente,
                    metrica=metrica,
                    dimension=dimension,
                    fecha=fin - dt.timedelta(days=i),
                    valor=v,
                )
            )
        MetricaDiaria.objects.bulk_create(filas, ignore_conflicts=True)

    def panel(self, ws=None, dias=28, interno=True):
        return pn.construir_panel(ws or self.ws, dias, HOY, interno=interno)

    def kpi(self, clave, **kw):
        return next(k for k in self.panel(**kw).kpis if k.clave == clave)

    def indicador(self, ws, fuente, metrica, **kw):
        return Indicador.objects.create(
            workspace=ws, nombre=f"{metrica}-{ws.name}", fuente=fuente, metrica=metrica, configurado=True, **kw
        )


class FuncionesPuras(TestCase):
    def test_periodo_valido(self):
        self.assertEqual([pn.periodo_valido(x) for x in ("7", "28", "90")], [7, 28, 90])
        for malo in (None, "", "abc", "13", "-7", "28; drop"):
            self.assertEqual(pn.periodo_valido(malo), 28)

    def test_trazo_corta_en_los_dias_sin_dato_no_dibuja_ceros(self):
        d = pn.trazo_tendencia([1, 2, None, 4, 5])
        self.assertEqual(d.count("M"), 2)  # dos tramos: el hueco no se une ni baja a 0
        self.assertNotIn("30.0", d.split("M")[1])  # el fondo de la caja (valor 0) nunca aparece solo por el hueco

    def test_trazo_vacio_con_menos_de_dos_puntos(self):
        self.assertEqual(pn.trazo_tendencia([None, None, 3]), "")
        self.assertEqual(pn.trazo_tendencia([]), "")

    def test_trazo_serie_plana_va_al_medio(self):
        self.assertIn("15.0", pn.trazo_tendencia([5, 5, 5]))

    def test_anillo_suma_100_y_omite_ceros_y_vacios(self):
        seg = pn.segmentos_anillo([("a", 50), ("b", 30), ("c", 20), ("d", 0), ("e", None)])
        self.assertEqual([s["nombre"] for s in seg], ["a", "b", "c"])
        self.assertAlmostEqual(sum(s["pct"] for s in seg), 100)
        self.assertEqual(pn.segmentos_anillo([("a", 0)]), [])

    def test_formatos(self):
        self.assertEqual(pn._entero(1234.4), "1.234")
        self.assertEqual(pn._entero(None), "—")
        self.assertEqual(pn._cambio(0.2), "0%")
        self.assertEqual(pn._cambio(-12.4), "-12%")
        self.assertEqual(pn._cambio(None), "")


class KpiTests(Base):
    def test_numero_cambio_y_sentido(self):
        self.poner(self.ws, G, "sessions", 110, 100)
        k = self.kpi("sessions")
        self.assertEqual(k.estado, "ok")
        self.assertEqual(k.valor_texto, "3.080")  # 110 * 28
        self.assertAlmostEqual(k.cambio_pct, 10)
        self.assertEqual((k.sentido, k.flecha, k.cambio_texto), ("mejora", "↗", "+10%"))
        self.assertTrue(k.trazo)

    def test_posicion_que_baja_es_mejora(self):
        self.poner(self.ws, S, "impressions", 100, 100)
        self.poner(self.ws, S, "position", 10, 14)
        k = self.kpi("position")
        self.assertEqual(k.sentido, "mejora")
        self.assertEqual(k.tendencia, "Mejoró su posición promedio")

    def test_sin_datos_no_es_cero(self):
        k = self.kpi("sessions")
        self.assertEqual((k.estado, k.valor_texto, k.valor), ("sin_datos", "—", None))
        self.assertEqual(k.tendencia, "Sin datos todavía")
        self.assertEqual(k.cambio_texto, "")

    def test_cero_medido_es_cero_real(self):
        self.poner(self.ws, G, "sessions", 0, 0)
        k = self.kpi("sessions")
        self.assertEqual(k.estado, "ok")
        self.assertEqual(k.valor_texto, "0")

    def test_periodo_previo_incompleto_es_reuniendo_no_cero(self):
        self.poner(self.ws, G, "sessions", 100, None)
        k = self.kpi("sessions")
        self.assertEqual(k.estado, "reuniendo")
        self.assertEqual(k.valor_texto, "—")
        self.assertEqual(k.tendencia, "Estamos reuniendo datos")

    def test_ctr_es_clics_sobre_impresiones_no_promedio_de_ctr(self):
        for i in range(56):
            dia = HOY - dt.timedelta(days=3 + i)
            for metrica, v in (
                ("clicks", 10 if i % 2 else 100),
                ("impressions", 1000 if i % 2 else 1000),
                ("ctr", 0.99),
            ):
                MetricaDiaria.objects.create(workspace=self.ws, fuente=S, metrica=metrica, fecha=dia, valor=v)
        k = self.kpi("ctr")
        self.assertAlmostEqual(k.valor, 55 / 1000)  # no 0.99

    def test_posicion_con_pocos_dias_es_reuniendo_no_cero(self):
        self.poner(self.ws, S, "impressions", 100, 100, n=5)
        self.poner(self.ws, S, "position", 10, 10, n=5)
        k = self.kpi("position")
        self.assertEqual((k.estado, k.valor_texto), ("reuniendo", "—"))

    def test_el_mini_grafico_sigue_los_datos_reales(self):
        fin = HOY - dt.timedelta(days=1)
        for i in range(56):
            MetricaDiaria.objects.create(
                workspace=self.ws, fuente=G, metrica="sessions", fecha=fin - dt.timedelta(days=i), valor=100 + (55 - i)
            )
        puntos = self.kpi("sessions").trazo.replace("M", "L").split("L")
        ys = [float(p.split()[1]) for p in puntos if p.strip()]
        self.assertGreater(len(set(ys)), 5)  # no es una línea plana
        self.assertGreater(ys[0], ys[-1])  # sube: el último día queda más arriba (y menor)

    def test_selector_cambia_la_ventana(self):
        # 7 días recientes en 200, los 21 anteriores en 100: el de 7 días ve la mejora; el de 28 la diluye.
        fin = HOY - dt.timedelta(days=1)
        for i in range(60):
            MetricaDiaria.objects.create(
                workspace=self.ws,
                fuente=G,
                metrica="sessions",
                fecha=fin - dt.timedelta(days=i),
                valor=200 if i < 7 else 100,
            )
        k7, k28 = self.kpi("sessions", dias=7), self.kpi("sessions", dias=28)
        self.assertAlmostEqual(k7.cambio_pct, 100)
        self.assertLess(k28.cambio_pct, 30)

    def test_search_console_respeta_su_rezago(self):
        # Datos de GSC solo hasta HOY-3: el último día que se mira es ese, no ayer.
        self.poner(self.ws, S, "clicks", 10, 10)
        k = self.kpi("clicks")
        self.assertEqual(k.estado, "ok")

    def test_fuente_sin_configurar_no_muestra_sus_tarjetas(self):
        self.con.gsc_cuenta_id = ""
        self.con.save()
        p = self.panel()
        self.assertTrue(p.kpis_ga4)
        self.assertEqual(p.kpis_gsc, [])


class SemaforoPorTarjeta(Base):
    def test_sin_indicador_es_gris_nunca_verde_ni_rojo(self):
        self.poner(self.ws, G, "sessions", 10, 100)  # caída enorme, pero nadie lo configuró
        k = self.kpi("sessions")
        self.assertEqual(k.color, servicios.GRIS)
        self.assertIn("Sin indicador", k.razon)

    def test_con_indicador_usa_las_reglas_del_semaforo(self):
        self.poner(self.ws, G, "sessions", 60, 100)
        ind = self.indicador(self.ws, G, "sessions", umbral_amarillo=10, umbral_rojo=25)
        from apps.indicadores.conector import sincronizar_indicadores

        sincronizar_indicadores(self.ws, G, HOY - dt.timedelta(days=80), HOY)
        k = self.kpi("sessions")
        self.assertEqual(k.color, servicios.ROJO)
        self.assertTrue(k.razon)
        self.assertEqual(ind.workspace, self.ws)

    def test_experimento_activo_amarillo_salvo_caida_roja(self):
        from apps.indicadores.conector import sincronizar_indicadores

        self.poner(self.ws, G, "sessions", 100, 100)
        ind = self.indicador(self.ws, G, "sessions")
        sincronizar_indicadores(self.ws, G, HOY - dt.timedelta(days=80), HOY)
        Experimento.objects.create(
            indicador=ind, titulo="Prueba", fecha_inicio=HOY - dt.timedelta(days=5), linea_base=2800
        )
        self.assertEqual(self.kpi("sessions").color, servicios.AMARILLO)
        p = self.panel()
        self.assertEqual([e.titulo for e in p.experimentos], ["Prueba"])

    def test_indicador_de_otro_cliente_no_da_color(self):
        self.poner(self.ws, G, "sessions", 10, 100)
        self.indicador(self.ws_b, G, "sessions")
        self.assertEqual(self.kpi("sessions").color, servicios.GRIS)


class SeccionesTests(Base):
    def test_embudo_sesiones_y_eventos_en_el_orden_configurado(self):
        self.poner(self.ws, G, "sessions", 100, 100)
        self.poner(self.ws, G, "key_event", 10, 10, dimension="cta")
        self.poner(self.ws, G, "key_event", 5, 5, dimension="formulario")
        self.poner(self.ws, G, "key_event", 1, 1, dimension="lead")
        e = self.panel().embudo
        self.assertEqual([x.nombre for x in e], ["Sesiones", "cta", "formulario", "lead"])
        self.assertEqual([x.valor_texto for x in e], ["2.800", "280", "140", "28"])
        self.assertEqual(e[2].paso_texto, "50,0% de la etapa anterior")
        self.assertEqual(e[0].ancho, 100)

    def test_embudo_evento_sin_datos_dice_sin_datos_todavia_no_cero(self):
        self.poner(self.ws, G, "sessions", 100, 100)
        self.poner(self.ws, G, "key_event", 10, 10, dimension="cta")
        e = self.panel().embudo
        self.assertEqual(e[3].valor_texto, "sin datos todavía")
        self.assertIsNone(e[3].valor)
        self.assertEqual(e[3].paso_texto, "")

    def test_embudo_no_necesita_el_periodo_anterior(self):
        self.poner(self.ws, G, "sessions", 100, None)
        self.assertEqual(self.panel().embudo[0].valor_texto, "2.800")

    def test_canales_ordenados_con_porcentaje_y_anillo(self):
        self.poner(self.ws, G, "channel_sessions", 30, 20, dimension="Organic Search")
        self.poner(self.ws, G, "channel_sessions", 10, 10, dimension="Direct")
        p = self.panel()
        self.assertEqual([c.nombre for c in p.canales], ["Organic Search", "Direct"])
        self.assertEqual(p.canales[0].pct_texto, "75%")
        self.assertEqual(p.canales[0].cambio_texto, "+50%")
        self.assertEqual([s["nombre"] for s in p.anillo], ["Organic Search", "Direct"])
        self.assertEqual(p.anillo_total, "1.120")

    def test_canales_sin_datos_quedan_vacios(self):
        p = self.panel()
        self.assertEqual((p.canales, p.anillo, p.anillo_total), ([], [], ""))

    def test_paginas_solo_en_vista_interna_y_con_ruta_corta(self):
        url = "https://ejemplo.test/servicios/seo"
        self.poner(self.ws, S, "page_clicks", 10, 5, dimension=url)
        self.assertEqual([p.ruta for p in self.panel(interno=True).paginas], ["/servicios/seo"])
        self.assertEqual(self.panel(interno=False).paginas, [])

    def test_experimentos_cerrados_no_aparecen_como_activos(self):
        ind = self.indicador(self.ws, G, "sessions")
        Experimento.objects.create(
            indicador=ind, titulo="Viejo", fecha_inicio=HOY - dt.timedelta(days=40), estado=Experimento.Estado.CERRADO
        )
        self.assertEqual(self.panel().experimentos, [])


class AislamientoTests(Base):
    def test_un_cliente_nunca_ve_numeros_de_otro(self):
        self.conectar(self.ws_b, eventos=["lead"])
        self.poner(self.ws_b, G, "sessions", 999, 999)
        self.poner(self.ws_b, G, "channel_sessions", 50, 50, dimension="Secreto")
        self.poner(self.ws_b, S, "page_clicks", 50, 50, dimension="https://b.test/secreto")
        self.poner(self.ws, G, "sessions", 1, 1)
        p = self.panel(self.ws)
        self.assertEqual(next(k for k in p.kpis if k.clave == "sessions").valor_texto, "28")
        self.assertEqual(p.canales, [])
        self.assertEqual(p.paginas, [])
        self.assertEqual(self.panel(self.ws_b).embudo[0].valor_texto, "27.972")

    def test_sin_conexion_panel_vacio(self):
        p = self.panel(self.ws_b)
        self.assertIsNone(p.conexion)
        self.assertFalse(p.hay_datos)
        self.assertEqual(p.kpis, [])


class VistasTests(Base):
    def setUp(self):
        super().setUp()
        self.cliente = User.objects.create_user(email="cliente@example.com", password=None)
        WorkspaceMembership.objects.create(user=self.cliente, workspace=self.ws, workspace_role="client")
        self.poner(self.ws, G, "sessions", 60, 100)
        self.poner(self.ws, S, "impressions", 100, 100)
        self.poner(self.ws, S, "page_clicks", 10, 5, dimension="https://ejemplo.test/interna")
        ind = self.indicador(self.ws, G, "sessions")
        from apps.indicadores.conector import sincronizar_indicadores

        sincronizar_indicadores(self.ws, G, HOY - dt.timedelta(days=80), HOY)
        Experimento.objects.create(
            indicador=ind,
            titulo="Nueva portada",
            descripcion="NOTA INTERNA SECRETA",
            fecha_inicio=HOY - dt.timedelta(days=3),
        )

    def interno(self, query=""):
        self.client.force_login(self.owner)
        return self.client.get(f"/workspace/{self.ws.id}/metricas/{query}")

    def portal(self, user, query=""):
        from apps.client_portal import views as pv

        req = RequestFactory().get("/portal/metrics/" + query)
        req.user = user
        req.portal_workspace = self.ws
        req.session = {}
        return (
            pv.portal_metrics.__wrapped__(req) if hasattr(pv.portal_metrics, "__wrapped__") else pv.portal_metrics(req)
        )

    def test_vista_interna_trae_semaforo_paginas_y_selector(self):
        r = self.interno("?dias=7")
        self.assertEqual(r.status_code, 200)
        html = r.content.decode()
        self.assertIn("Vista interna", html)
        self.assertIn('<span class="bbd-sem', html)
        self.assertIn("/interna", html)
        self.assertIn("Indicador:", html)
        self.assertIn('href="?dias=90"', html)
        self.assertIn("Últimos 7 días", html)

    def test_periodo_invalido_cae_a_28(self):
        self.assertIn("Últimos 28 días", self.interno("?dias=999").content.decode())

    def test_vista_del_cliente_sin_semaforo_ni_paginas_ni_notas_internas(self):
        r = self.portal(self.cliente)
        html = r.content.decode()
        self.assertEqual(r.status_code, 200)
        self.assertNotIn('<span class="bbd-sem', html)  # sin colores por defecto
        self.assertNotIn("/interna", html)
        self.assertNotIn("NOTA INTERNA SECRETA", html)
        self.assertNotIn("Páginas con más clics", html)
        self.assertNotIn("Vista interna", html)
        self.assertIn("Estamos probando: Nueva portada", html)
        self.assertIn("Bajó 40% frente al período anterior", html)

    def test_cliente_con_semaforo_completo_prendido_ve_colores(self):
        ConfigSemaforo.objects.create(workspace=self.ws, semaforo_completo_al_cliente=True)
        self.assertIn('<span class="bbd-sem', self.portal(self.cliente).content.decode())

    def test_cliente_sin_datos_ve_mensaje_amable(self):
        MetricaDiaria.objects.all().delete()
        html = self.portal(self.cliente).content.decode()
        self.assertIn("Pronto vas a ver tus métricas aquí", html)

    def test_miembro_cliente_no_entra_a_la_vista_interna(self):
        self.client.force_login(self.cliente)
        self.assertIn(self.client.get(f"/workspace/{self.ws.id}/metricas/").status_code, (302, 403))
