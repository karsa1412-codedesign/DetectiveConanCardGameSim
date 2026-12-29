<?php
/*
 * Publicación de traducciones desde la app del administrador.
 *
 * POST JSON: {"idioma": "es", "nombres": {ja: trad}, "rasgos": {...}, "textos": {...}, "reemplazar": false}
 * Cabecera:  Authorization: Bearer <clave_publicar>
 *
 * Mezcla lo recibido con lo que ya hay (o lo reemplaza si "reemplazar" es true), escribe
 * traducciones/<idioma>.json y actualiza traducciones/indice.json. Solo se ejecuta cuando
 * publica el administrador: las apps de los usuarios leen los .json directamente.
 */
declare(strict_types=1);
header('Content-Type: application/json; charset=utf-8');
header('X-Content-Type-Options: nosniff');

function salir(int $codigo, array $datos): void {
    http_response_code($codigo);
    echo json_encode($datos, JSON_UNESCAPED_UNICODE);
    exit;
}

if (($_SERVER['REQUEST_METHOD'] ?? '') !== 'POST') {
    salir(405, ['error' => 'Solo POST.']);
}
$cfg = require __DIR__ . '/privado/config.php';
$clave = (string)($cfg['clave_publicar'] ?? '');
if ($clave === '' || $clave === 'CAMBIA-ESTO-POR-TU-FRASE' || strlen($clave) < 12) {
    salir(503, ['error' => 'El servidor aún no tiene contraseña de publicación (privado/config.php).']);
}

// cabecera Authorization (algunos alojamientos la pasan con otro nombre)
$auth = $_SERVER['HTTP_AUTHORIZATION'] ?? $_SERVER['REDIRECT_HTTP_AUTHORIZATION'] ?? '';
if ($auth === '' && function_exists('getallheaders')) {
    foreach (getallheaders() as $k => $v) {
        if (strtolower($k) === 'authorization' || strtolower($k) === 'x-clave') { $auth = $v; }
    }
}
$token = preg_replace('/^Bearer\s+/i', '', trim((string)$auth));
if (!hash_equals(hash('sha256', $clave), hash('sha256', (string)$token))) {
    sleep(2);   // frena a quien pruebe contraseñas
    salir(401, ['error' => 'Contraseña de publicación incorrecta.']);
}

$max = (int)($cfg['max_bytes'] ?? 20 * 1024 * 1024);
$cuerpo = file_get_contents('php://input', false, null, 0, $max + 1);
if ($cuerpo === false || strlen($cuerpo) > $max) {
    salir(413, ['error' => 'Publicación demasiado grande.']);
}
$datos = json_decode($cuerpo, true);
if (!is_array($datos)) {
    salir(400, ['error' => 'JSON no válido.']);
}
$idioma = (string)($datos['idioma'] ?? '');
if (!in_array($idioma, $cfg['idiomas'] ?? [], true) || !preg_match('/^[a-z]{2}$/', $idioma)) {
    salir(400, ['error' => 'Idioma no admitido.']);
}

$dir = __DIR__ . '/traducciones';
$archivo = "$dir/$idioma.json";
$cerrojo = fopen("$dir/.cerrojo", 'c');
if ($cerrojo === false || !flock($cerrojo, LOCK_EX)) {
    salir(500, ['error' => 'No se pudo bloquear la carpeta de traducciones.']);
}

$actual = ['nombres' => [], 'rasgos' => [], 'textos' => []];
if (empty($datos['reemplazar']) && is_file($archivo)) {
    $prev = json_decode((string)file_get_contents($archivo), true);
    if (is_array($prev)) {
        foreach (array_keys($actual) as $tipo) {
            if (isset($prev[$tipo]) && is_array($prev[$tipo])) { $actual[$tipo] = $prev[$tipo]; }
        }
    }
}
$nuevas = 0;
foreach (array_keys($actual) as $tipo) {
    $bloque = $datos[$tipo] ?? [];
    if (!is_array($bloque)) { continue; }
    foreach ($bloque as $ja => $trad) {
        if (!is_string($ja) || !is_string($trad) || $ja === '' || strlen($ja) > 4000 || strlen($trad) > 8000) {
            continue;
        }
        $trad = trim($trad);
        if ($trad === '') { unset($actual[$tipo][$ja]); continue; }
        if (($actual[$tipo][$ja] ?? null) !== $trad) { $nuevas++; }
        $actual[$tipo][$ja] = $trad;
    }
}

$json = json_encode(['idioma' => $idioma, 'nombres' => (object)$actual['nombres'],
                     'rasgos' => (object)$actual['rasgos'], 'textos' => (object)$actual['textos']],
                    JSON_UNESCAPED_UNICODE | JSON_UNESCAPED_SLASHES);
$tmp = "$archivo.tmp";
if (file_put_contents($tmp, $json) === false || !rename($tmp, $archivo)) {
    salir(500, ['error' => 'No se pudo escribir el archivo de traducciones.']);
}

// índice: huella y fecha de cada idioma
$ruta_indice = "$dir/indice.json";
$indice = is_file($ruta_indice) ? json_decode((string)file_get_contents($ruta_indice), true) : null;
if (!is_array($indice)) { $indice = ['formato' => 1, 'idiomas' => []]; }
$indice['idiomas'][$idioma] = [
    'huella' => hash('sha256', $json),
    'fecha' => gmdate('c'),
    'bytes' => strlen($json),
    'entradas' => count($actual['nombres']) + count($actual['rasgos']) + count($actual['textos']),
];
$tmp = "$ruta_indice.tmp";
file_put_contents($tmp, json_encode($indice, JSON_UNESCAPED_UNICODE | JSON_PRETTY_PRINT));
rename($tmp, $ruta_indice);
flock($cerrojo, LOCK_UN);

salir(200, ['ok' => true, 'idioma' => $idioma, 'cambios' => $nuevas,
            'entradas' => $indice['idiomas'][$idioma]['entradas']]);
