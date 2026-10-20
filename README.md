# Citywin: historias automáticas de Instagram

Aplicación Python 3.10+ para ejecutar en Ubuntu. Selecciona las imágenes ya subidas a Cloudinary y publica historias a través de la API de Meta. Usa Instagram Login de forma predeterminada y admite Facebook Login como opción. No necesita tener encendida la PC local.

## Horarios configurados

Zona horaria: **America/Buenos_Aires (Argentina)**.

| Hora | Imagen seleccionada |
| --- | --- |
| 01:00 | bono_100, NOCHE |
| 02:30 | faltan_30 |
| 07:00 | estamos_activos |
| 12:00 | bono_100, MAÑANA |
| 15:00 | extra, imagen del día |
| 16:30 | estamos_activos, desplazada 15 posiciones |
| 20:00 | bono_100, TARDE |
| 21:30 | faltan_30, desplazada 15 posiciones |

Se usa el día calendario local: a la 01:00 del día 21 se usa `21 NOCHE`, no la imagen del día 20. Las publicaciones de las 02:30 y 07:00 usan la imagen con el número del día. Las de las 16:30 y 21:30 usan la imagen de 15 posiciones después en un ciclo de **31 imágenes**: día 1 → imagen 16; día 16 → imagen 31; día 17 → imagen 1; día 20 → imagen 4; día 31 → imagen 15. El desplazamiento se configura por horario con `desplazamiento_dias`; su ausencia equivale a 0. No cambia la fecha ni la hora de publicación.

Al comenzar el mes vuelve a usarse el día 1 como referencia. El catálogo mantiene 31 imágenes incluso en febrero: por ejemplo, el 28 de febrero usa la imagen 28 en la primera publicación y la 12 en la segunda. `extra` se publica una vez por día a las **15:00**, con la imagen que corresponde al día calendario y sin desplazamiento. En total se programan ocho historias diarias. El catálogo conserva los identificadores remotos existentes, incluidos espacios, tildes y la variante `29 MAÑANAA`.

## Desarrollo local en Windows

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe historias.py plan --fecha 2026-10-31
.\.venv\Scripts\python.exe historias.py ejecutar --simular --ahora "2026-10-31T16:30:00-03:00"
```

`plan` muestra el día completo; `ejecutar --simular` muestra solo los horarios vencidos en los últimos 15 minutos. Ambos funcionan sin credenciales, sin llamadas a Meta y sin escribir registros de publicación. También se puede ejecutar `ejecutar` sin flags: es simulación por defecto.

## Configuración de Meta

La configuración de Citywin usa **Instagram API con Instagram Login**, host `graph.instagram.com`. En el panel de la app, abrir el caso de uso de Instagram y su configuración con inicio de sesión de Instagram. En **Permisos y funciones**, habilitar los permisos `instagram_business_basic` e `instagram_business_content_publish`. Después, en **Genera identificadores de acceso**, conectar la cuenta de Instagram y generar su token. La cuenta de prueba debe tener el rol correspondiente y aceptar la invitación que indique Meta. No se necesitan permisos de mensajes, comentarios ni webhooks para este publicador de historias.

Estos permisos se solicitan en el flujo de autorización de Instagram. Los permisos `pages_show_list`, `instagram_basic` e `instagram_content_publish` pertenecen al flujo alternativo con Facebook Login.

Completar `.env` con:

- `META_LOGIN_MODE`: `instagram` para esta configuración.
- `META_ACCESS_TOKEN`: token de la cuenta de Instagram generado por esta integración.
- `INSTAGRAM_ACCOUNT_ID`: ID de la cuenta de Instagram. El identificador de la **aplicación** visible en el panel de Meta es otro valor y no se usa aquí.
- `META_GRAPH_VERSION`: versión seleccionada y admitida en tu app de Meta, con formato `vN.0`.
- `ACTIVAR_PUBLICACION`: dejar `false` mientras se revisa la configuración.

Para obtener el ID de la cuenta, primero completar token, modo y versión en `.env`; el ID puede quedar vacío durante esta consulta de solo lectura:

```powershell
.\.venv\Scripts\python.exe historias.py identificar-cuenta
```

Copiar el valor `INSTAGRAM_ACCOUNT_ID=...` que devuelve el programa al `.env`. Consulta `/me?fields=user_id,username` con el token de Instagram. No muestra el token ni modifica el archivo automáticamente. Después verificar la coincidencia entre el token y el ID configurado:

```powershell
.\.venv\Scripts\python.exe historias.py verificar-cuenta
```

Esta consulta confirma que se puede leer la cuenta y muestra su usuario. No certifica por sí sola los permisos de publicación ni publica una historia de prueba. La validación real de publicación requiere una llamada de publicación y genera una historia visible.

Como alternativa compatible, `META_LOGIN_MODE=facebook` usa `graph.facebook.com`: requiere el token y el ID del flujo con Facebook Login y una página vinculada. Con este modo, obtener el ID desde `instagram_business_account` de la página; `identificar-cuenta` corresponde exclusivamente a Instagram Login. Antes de activar cualquier modo, verificar permisos, activos asignados, tipo de cuenta admitido para historias y vencimiento del token en Meta.

Las URLs del catálogo piden JPEG de calidad 85 a Cloudinary para entregar las imágenes en un formato adecuado para Meta; los originales PNG permanecen en Cloudinary. Son URLs públicas. Este proyecto no necesita las claves privadas de Cloudinary en la VPS.

## Repositorio Git y despliegue en Ubuntu

El repositorio debe contener código, catálogo, horarios y plantillas. `.env`, entornos virtuales y bases de datos se excluyen mediante `.gitignore`. Las imágenes originales permanecen en el proyecto de subida local y en Cloudinary, no en este repositorio.

En la VPS, preparar acceso de **solo lectura** al repositorio privado con una deploy key de GitHub. La clave privada se guarda en la VPS; su clave pública se agrega en GitHub, en Settings → Deploy keys, sin habilitar escritura. Verificá la identidad de GitHub al establecer la primera conexión SSH.

```bash
# Reemplazar USUARIO por el propietario real del repositorio.
git clone git@github.com:USUARIO/citywin-instagram-automatico.git
cd citywin-instagram-automatico
sudo bash deploy/instalar.sh
sudo nano /opt/citywin-historias/.env
```

El instalador crea un usuario de servicio dedicado, instala dependencias y copia una versión ejecutable a `/opt/citywin-historias`. En una instalación nueva deja el timer desactivado. Las credenciales pertenecen al servidor; no se guardan dentro del clon ni en GitHub.

Revisar cuenta y plan en la VPS:

```bash
sudo -u citywin-historias /opt/citywin-historias/.venv/bin/python /opt/citywin-historias/historias.py verificar-cuenta
sudo -u citywin-historias /opt/citywin-historias/.venv/bin/python /opt/citywin-historias/historias.py plan
sudo -u citywin-historias /opt/citywin-historias/.venv/bin/python /opt/citywin-historias/historias.py ejecutar --simular
```

Después de revisar cuenta, imágenes y horarios, configurar `ACTIVAR_PUBLICACION=true` en `/opt/citywin-historias/.env` y activar:

```bash
sudo systemctl enable --now citywin-historias.timer
sudo systemctl list-timers citywin-historias.timer
sudo journalctl -u citywin-historias.service -n 50 --no-pager
```

El timer revisa cada minuto. El programa interpreta los horarios en Argentina aunque el reloj de la VPS esté configurado en UTC. Puede publicar el horario actual si se activa dentro de su ventana de recuperación de 15 minutos.

Para actualizar desde el clon:

```bash
git pull --ff-only
sudo bash deploy/instalar.sh
```

Si se actualiza desde la primera versión de Citywin, añadir `META_LOGIN_MODE=instagram` a `/opt/citywin-historias/.env` y usar el token y el ID de **Instagram Login**. La ausencia de `META_LOGIN_MODE` selecciona Instagram Login por defecto en la versión actual. Para conservar una integración anterior de Facebook Login hay que definir `META_LOGIN_MODE=facebook` explícitamente. No cambiar el modo de una integración activa sin comprobar su token e ID.

El instalador pausa un timer previamente activo, espera la ejecución actual, instala el código y lo reanuda después de una actualización exitosa. Conserva `.env` y el registro de publicaciones. Si la actualización falla, el timer puede quedar detenido: revisar el error y repetir la instalación. No usar `git reset --hard` como procedimiento de actualización.

## Registro, reinicios y fallos

- SQLite identifica cada publicación por cuenta, fecha completa y horario. Las dos publicaciones diarias de una misma imagen tienen IDs de horario distintos.
- En la VPS, el estado persiste en `/var/lib/citywin-historias/publicaciones.sqlite3`. No borrar este archivo ni restaurar una copia antigua sin revisar el historial, porque se perdería el registro de duplicados.
- Un bloqueo impide ejecutar dos procesos simultáneos sobre la misma base.
- Antes de llamar a `media_publish`, se guarda el estado `publicando`. Si se pierde la respuesta, el estado queda `incierta`: se consulta el contenedor, pero no se repite automáticamente la publicación. Si Meta confirma `PUBLISHED`, se registra como publicada.
- El contenedor puede terminar de procesarse entre una revisión y la siguiente. Se reutiliza el mismo contenedor.
- Los reintentos automáticos solo ocurren dentro de la ventana de 15 minutos de cada horario. Después no se publica contenido atrasado de golpe. Las publicaciones inciertas que no se confirmaron dentro de esa ventana requieren revisión manual del contenedor en Meta.
- Un error de token, permisos, contenedor o red se registra en el journal. El token no se guarda en SQLite ni se imprime en logs.
- El token puede vencer o ser revocado: actualizar `.env` cuando corresponda. Todavía no se implementa renovación automática ni alertas externas.

Consultar el historial del servicio usando la misma ruta de base que systemd:

```bash
sudo -u citywin-historias env BASE_DATOS=/var/lib/citywin-historias/publicaciones.sqlite3 /opt/citywin-historias/.venv/bin/python /opt/citywin-historias/historias.py estado
```

Para pausar las siguientes publicaciones: `sudo systemctl stop citywin-historias.timer`. Si una publicación ya está ejecutándose, puede terminar. Para retomar: `sudo systemctl start citywin-historias.timer`.

## Actualizar el catálogo

Después de subir archivos nuevos mediante el uploader original, regenerar `catalogo.json` localmente y guardar ese cambio en Git:

```powershell
.\.venv\Scripts\python.exe generar_catalogo.py --origen "../proyecto_cloudinary/imagenes" --env-cloudinary "../proyecto_cloudinary/.env"
```

Este comando reconstruye las URLs a partir de los IDs deterministas del uploader. No comprueba por sí solo que los recursos hayan sido subidos; primero completar la subida. Si cambian las reglas de nombres del uploader, actualizar también este generador.

## Referencias

- [Colección oficial de Meta: Instagram API con Facebook Login](https://www.postman.com/meta/instagram/folder/u4g5a2a/instagram-api-with-facebook-login)
- [Colección oficial de Meta: Instagram Login](https://www.postman.com/meta/instagram/documentation/6yqw8pt/instagram-api?entity=request-23987686-af579d08-121e-4897-8f45-5fd41ace49df)
- [Publicación de contenido en Instagram](https://developers.facebook.com/docs/instagram-platform/content-publishing/)
- [SDK oficial de Meta: campos y endpoints de IGUser](https://github.com/facebook/facebook-python-business-sdk/blob/main/facebook_business/adobjects/iguser.py)
- [SDK oficial de Meta: usuario de Instagram Login](https://github.com/facebook/facebook-python-business-sdk/blob/main/facebook_business/adobjects/iguserforigonlyapi.py)
- [Formatos y conversión en Cloudinary](https://cloudinary.com/documentation/image_format_support)
