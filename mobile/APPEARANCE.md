# Apariencia clara y oscura

En PC y navegador, el menú lateral incluye un botón directo «Modo oscuro» o
«Modo claro». En ventanas estrechas se ofrece el icono en Inicio; también está
disponible en el acceso de PC. En Android/iOS se cambia desde Más (o Gestión
para Administración) → Configuración → Apariencia.

El tema claro es el valor inicial. La selección se guarda localmente mediante
`shared_preferences`, con la clave `club_appearance_v1` y únicamente el valor
`light` o `dark`. No depende del rol ni del usuario y se conserva al salir de
la cuenta. No se guarda ninguna credencial. Si el navegador impide guardar
preferencias, el tema elegido sigue disponible durante esa ejecución.

Ambas paletas derivan del verde del club y se aplican en la raíz de Flutter,
incluidos los navegadores interiores, formularios, diálogos y pantallas de pago.
Cambiar de tema conserva la ruta y los formularios que ya estaban abiertos.
Las etiquetas de estado financiero adaptan también sus colores en oscuro,
conservando el texto y el icono para distinguir los estados.

Es un cambio de Flutter. No requiere migraciones ni configuración nueva en
Render, Neon o Firebase. No se genera una APK de distribución.
