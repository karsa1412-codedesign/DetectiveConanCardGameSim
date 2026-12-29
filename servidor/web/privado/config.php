<?php
// Contraseña de publicación de traducciones.
// Cámbiala por una frase larga y pon la MISMA en el config.ini de tu ordenador:
//   [servidor]
//   clave_publicar = (la misma frase)
// Este archivo nunca se muestra a nadie: es PHP y además la carpeta «privado» está bloqueada.
return [
    'clave_publicar' => 'CAMBIA-ESTO-POR-TU-FRASE',
    // idiomas que se aceptan
    'idiomas' => ['es', 'ca', 'en', 'fr', 'it', 'pt', 'de'],
    // tamaño máximo de una publicación (bytes)
    'max_bytes' => 20 * 1024 * 1024,
];
