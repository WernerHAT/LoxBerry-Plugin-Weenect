<?php
// Oeffentlicher Endpunkt fuer Loxone-Virtuelle-Ausgaenge (nur im LAN erreichbar halten!)
// /plugins/weenect/cmd.php?t=<tracker>&c=<interval|flash|ring|vibrate|refresh|superlive>&v=<wert>
require_once "loxberry_system.php";
header("Content-Type: application/json");

$allowed = ["alarm", "interval", "flash", "light", "ring", "vibrate", "refresh", "superlive"];
$t = $_GET["t"] ?? ($_GET["tracker"] ?? "");
$c = strtolower($_GET["c"] ?? ($_GET["cmd"] ?? ""));
$v = $_GET["v"] ?? ($_GET["value"] ?? "");

if (!in_array($c, $allowed, true) || !preg_match('/^[A-Za-z0-9_]{0,64}$/', $t) || !preg_match('/^[A-Za-z0-9._]{0,16}$/', $v)) {
    http_response_code(400);
    echo json_encode(["ok" => false, "error" => "ungueltige Parameter"]);
    exit;
}

$envp = "LBHOMEDIR=" . escapeshellarg($lbhomedir)
      . " LBPCONFIG=" . escapeshellarg(dirname($lbpconfigdir))
      . " LBPDATA=" . escapeshellarg(dirname($lbpdatadir))
      . " LBPLOG=" . escapeshellarg(dirname($lbplogdir))
      . " LBSCONFIG=" . escapeshellarg("$lbhomedir/config/system");
$out = shell_exec("$envp python3 " . escapeshellarg("$lbpbindir/weenect.py") . " cmd "
    . escapeshellarg($t) . " " . escapeshellarg($c) . " " . escapeshellarg($v) . " 2>/dev/null");
echo $out ?: json_encode(["ok" => false, "error" => "keine Antwort"]);
