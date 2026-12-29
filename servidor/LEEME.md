# Servidor de traducciones (subdominio en cdmon)

En el servidor solo hay archivos estáticos (las traducciones) y un script PHP pequeño
(`publicar.php`) que se ejecuta únicamente cuando el administrador publica desde su app.
Las apps de los usuarios solo leen archivos `.json`, como si fueran imágenes de una web:
no hay ningún programa funcionando todo el rato ni base de datos.

## Contenido de `web/`

| Archivo | Para qué sirve |
|---|---|
| `index.html` | Página informativa del subdominio |
| `publicar.php` | Recibe las traducciones del administrador (con contraseña) |
| `privado/config.php` | La contraseña de publicación (carpeta bloqueada desde fuera) |
| `traducciones/` | Aquí se escriben `indice.json` y `es.json`, `ca.json`… |
| `.htaccess` | Protecciones (no listar carpetas, bloquear `privado/`, no ejecutar PHP en `traducciones/`) |

## Pasos en cdmon

1. **Crear el subdominio** en el panel de cdmon (por ejemplo `simconan.puntdepartida.net`) y activar
   el certificado **SSL de Let's Encrypt**. La app solo se conecta por `https`.
2. **Subir el contenido de `web/`** a la carpeta del subdominio, por FTP (FileZilla) o con el
   gestor de archivos del panel. Activa «mostrar archivos ocultos» para que se suban los `.htaccess`.
3. **Cambiar la contraseña**: edita `privado/config.php` en el servidor y sustituye
   `CAMBIA-ESTO-POR-TU-FRASE` por una frase larga (mínimo 12 caracteres; mejor 4 o 5 palabras).
4. **Comprobar**:
   - `https://simconan.puntdepartida.net/` → muestra la página informativa.
   - `https://simconan.puntdepartida.net/privado/config.php` → página en blanco o «Forbidden» (nunca la contraseña).
   - `https://simconan.puntdepartida.net/traducciones/indice.json` → «Not Found» hasta la primera publicación.
5. **En tu ordenador**, añade al `config.ini` de la app (la misma carpeta donde están ahora tus
   claves de DeepL):

   ```ini
   [servidor]
   url = https://simconan.puntdepartida.net
   clave_publicar = (la misma frase que pusiste en privado/config.php)
   ```

6. Abre la app → **Cartas y descargas → Traducción** y pulsa **Publicar** en cada idioma.
   Después de publicar, `indice.json` ya existe y las apps lo descargan solas al arrancar.

Si al publicar sale «No se pudo escribir el archivo de traducciones», da permiso de escritura a la
carpeta `traducciones/` (755 o 775 desde el gestor de archivos).

## Consumo

- Publicar el catálogo completo de un idioma: menos de 1 MB, una vez cuando hay cartas nuevas.
- Cada app, al abrirse: lee `indice.json` (menos de 1 KB) y solo descarga un idioma si ha cambiado.
