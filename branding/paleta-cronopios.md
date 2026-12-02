# Paleta Cronopios

Oscuro es el original y va por defecto; claro es una opción. Fuente única en CSS: `static/css/cronopios-paleta.css` (copia idéntica en `branding/paleta-cronopios.css`). Datos para otras herramientas: `paleta-cronopios.json`.

No hay naranja. Rojo, amarillo y verde se usan solo para estados.

## Violeta

| Nombre | Hex | Origen |
|---|---|---|
| `violeta-900` | `#281446` | origen: degradado de las piezas |
| `violeta-800` | `#3B2F5A` | muestra: bienvenida |
| `violeta-700` | `#523D75` | muestra: bienvenida |
| `violeta-600` | `#684C90` | muestra: bienvenida |
| `violeta-500` | `#8F6EBD` | muestra: tarjeta |
| `violeta-400` | `#A383D0` | muestra: tarjeta |
| `violeta-300` | `#C8A0FF` | origen: luz de las piezas |

## Azul

| Nombre | Hex | Origen |
|---|---|---|
| `azul-noche` | `#0C212C` | muestra: banner |
| `azul-900` | `#0A1E3C` | origen: degradado de las piezas |
| `azul-700` | `#39698B` | muestra: tarjeta |
| `azul-500` | `#5C9FC5` | muestra: tarjeta |
| `azul-300` | `#7DD3FC` | origen: luz de las piezas |

## Verde

| Nombre | Hex | Origen |
|---|---|---|
| `verde-900` | `#063C30` | origen: degradado de las piezas |
| `verde-800` | `#0E582F` | muestra: tarjeta |
| `verde-700` | `#13824F` | muestra: tarjeta |
| `verde-500` | `#2AC172` | muestra: tarjeta |
| `verde-acento` | `#2BFF88` | el verde original de Cronopios |
| `verde-luz` | `#B6FFD6` | brillo de la esfera |

## Degradados

| Nombre | Uso | CSS |
|---|---|---|
| `bienvenida` | Fondo morado fijo de la bienvenida (cliente y agencia). Lleva textura y curvas encima. | `linear-gradient(100deg,#0E1121 0%,#1A1931 15%,#292343 35%,#3B2F5A 55%,#523D75 75%,#684C90 100%), radial-gradient(520px 300px at 82% 18%,rgba(154,121,201,.65),transparent 70%)` |
| `violeta` | Piezas y tarjetas en violeta. | `linear-gradient(180deg,#281446 0%,#684C90 55%,#C8A0FF 100%)` |
| `azul` | Piezas y tarjetas en azul. | `linear-gradient(180deg,#0A1E3C 0%,#39698B 55%,#7DD3FC 100%)` |
| `verde` | Piezas y tarjetas en verde (acento). | `linear-gradient(180deg,#063C30 0%,#13824F 55%,#2BFF88 100%)` |
| `banner` | Banner de reportes. | `linear-gradient(120deg,#0B1A2A 0%,#0F3A2C 55%,#133B2E 100%)` |
| `boton` | Botón principal y pestaña activa, en oscuro. | `linear-gradient(135deg,#A383D0 0%,#5C9FC5 100%)` |

## Oscuro

| Nombre | Hex | Uso |
|---|---|---|
| `fondo` | `#030A14` | página |
| `franja` | `#050B14` | franja «Esta semana» |
| `bienvenida-izq` | `#0E1121` | inicio del degradado morado |
| `panel` | `#08131F` | tarjetas |
| `panel-2` | `#0A1A2B` | zonas internas |
| `linea` | `#132235` | bordes |
| `linea-2` | `#1D3A40` | bordes marcados |
| `texto` | `#E6F0F8` | texto principal |
| `texto-2` | `#8DA5BA` | texto secundario |
| `texto-3` | `#58728A` | solo detalles |

## Claro

| Nombre | Hex | Uso |
|---|---|---|
| `fondo` | `#F4F4F1` | página, blanco opaco sin tono crema |
| `tarjeta` | `#FBFBF9` | tarjetas |
| `panel-2` | `#EEEEEA` | zonas internas |
| `linea` | `#DEDED8` | bordes |
| `linea-2` | `#C8C8C1` | bordes marcados |
| `texto` | `#1C1917` | texto principal |
| `texto-2` | `#57534E` | texto secundario |
| `texto-3` | `#6F6A63` | detalles |
| `violeta` | `#5B3FA0` | botones, pestañas, enlaces |
| `azul` | `#1F5F99` | detalles, foco |
| `verde` | `#0C7655` | acento |
| `tinte-violeta` | `#EFE9FA` | fondos suaves |
| `tinte-azul` | `#E6F2FA` | fondos suaves |
| `tinte-verde` | `#E4F4EC` | fondos suaves |

## Estados

| Tema | Rojo | Amarillo | Verde |
|---|---|---|---|
| Oscuro | rojo `#FF5C6C` | amarillo `#FFC53D` | verde `#2BFF88` |
| Claro | rojo `#C62833` | amarillo `#8F5B00` | verde `#0C7655` |

## Botones

- Principal, oscuro: `linear-gradient(135deg,#A383D0,#5C9FC5)` con texto `#070B16`.
- Principal, claro: `#5B3FA0` con texto `#FFFFFF`.
- Aprobar: verde, `#2BFF88` con texto `#030A14` (oscuro) y `#0C7655` con texto `#FFFFFF` (claro).

## Series de los gráficos

- Oscuro: `#A383D0`, `#5C9FC5`, `#2BFF88`.
- Claro: `#5B3FA0`, `#1F5F99`, `#0C7655`.

## Tipografía

Outfit 300 para textos, Outfit 500 a 800 para títulos, Instrument Serif cursiva para la palabra destacada y JetBrains Mono en mayúsculas espaciadas para etiquetas y botones.

## Contraste (WCAG)

| Par | Colores | Relación |
|---|---|---|
| Texto sobre fondo (oscuro) | `#E6F0F8` sobre `#030A14` | 17.2:1 |
| Texto secundario sobre panel (oscuro) | `#8DA5BA` sobre `#08131F` | 7.32:1 |
| Verde acento sobre fondo (oscuro) | `#2BFF88` sobre `#030A14` | 14.91:1 |
| Texto oscuro sobre botón violeta (oscuro) | `#070B16` sobre `#A383D0` | 6.28:1 |
| Texto oscuro sobre botón azul (oscuro) | `#070B16` sobre `#5C9FC5` | 6.76:1 |
| Violeta claro sobre fondo (oscuro, enlaces) | `#A383D0` sobre `#030A14` | 6.35:1 |
| Azul claro sobre fondo (oscuro, enlaces) | `#5C9FC5` sobre `#030A14` | 6.83:1 |
| Texto sobre fondo (claro) | `#1C1917` sobre `#F4F4F1` | 15.87:1 |
| Texto secundario sobre tarjeta (claro) | `#57534E` sobre `#FBFBF9` | 7.36:1 |
| Blanco sobre botón violeta (claro) | `#FFFFFF` sobre `#5B3FA0` | 7.88:1 |
| Violeta sobre tarjeta (claro, enlaces) | `#5B3FA0` sobre `#FBFBF9` | 7.61:1 |
| Azul sobre tarjeta (claro) | `#1F5F99` sobre `#FBFBF9` | 6.42:1 |
| Verde sobre tarjeta (claro) | `#0C7655` sobre `#FBFBF9` | 5.42:1 |
| Texto blanco sobre la bienvenida (centro) | `#F2F7FB` sobre `#3B2F5A` | 11.19:1 |
