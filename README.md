# Citywin: historias automáticas de Instagram

Aplicación Python 3.10+ para ejecutar en Ubuntu. Selecciona las imágenes ya subidas a Cloudinary y publica historias a través de la API de Meta con Facebook Login. No necesita tener encendida la PC local.

## Horarios configurados

Zona horaria: **America/Buenos_Aires (Argentina)**.

| Hora | Imagen del día |
| --- | --- |
| 01:00 | bono_100, NOCHE |
| 02:30 | faltan_30 |
| 07:00 | estamos_activos |
| 12:00 | bono_100, MAÑANA |
| 16:30 | estamos_activos |
| 20:00 | bono_100, TARDE |
| 21:30 | faltan_30 |

Se usa el día calendario local: a la 01:00 del día 21 se usa `21 NOCHE`, no la imagen del día 20. La numeración vuelve al día 1 al comenzar cada mes; los meses más cortos usan solo sus días existentes. `extra` está en el catálogo pero no está programado. El catálogo conserva los identificadores remotos existentes, incluidos espacios, tildes y la variante `29 MAÑANAA`.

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

Esta primera implementación usa **Instagram API con Facebook Login**, host `graph.facebook.com`. Requiere una cuenta Instagram de tipo Empresa vinculada a una página de Facebook y un token con permisos para publicar. El token de una integración con Instagram Login usa otro flujo y no debe mezclarse con este.

Completar `.env` con:

- `META_ACCESS_TOKEN`: token válido para la página/cuenta de esta integración.
- `INSTAGRAM_ACCOUNT_ID`: ID de Instagram, no el ID de la página de Facebook.
- `META_GRAPH_VERSION`: versión seleccionada y admitida en tu app de Meta, con formato `vN.0`.
- `ACTIVAR_PUBLICACION`: dejar `false` mientras se revisa la configuración.

La colección oficial de Meta documenta permisos como `instagram_basic`, `instagram_content_publish`, `pages_read_engagement` y `pages_show_list` para el flujo de descubrimiento de páginas. El tipo exacto de token, sus activos asignados, permisos y vencimiento deben verificarse en tu app antes de activar el proceso.

```powershell
.\.venv\Scripts\python.exe historias.py verificar-cuenta
```

Esta consulta confirma que se puede leer la cuenta y muestra su usuario. No certifica por sí sola los permisos de publicación ni publica una historia de prueba. La validación real de publicación requiere una llamada de publicación y genera una historia visible.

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
- [Publicación de contenido en Instagram](https://developers.facebook.com/docs/instagram-platform/content-publishing/)
- [SDK oficial de Meta: campos y endpoints de IGUser](https://github.com/facebook/facebook-python-business-sdk/blob/main/facebook_business/adobjects/iguser.py)
- [Formatos y conversión en Cloudinary](https://cloudinary.com/documentation/image_format_support)
