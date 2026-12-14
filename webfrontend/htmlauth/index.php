<?php
error_reporting(E_ALL);
ini_set("display_errors", "1");
register_shutdown_function(function () {
    $e = error_get_last();
    if ($e && in_array($e["type"], [E_ERROR, E_PARSE, E_CORE_ERROR, E_COMPILE_ERROR], true)) {
        echo "<div style='background:#fdd;border:2px solid #c00;padding:10px;margin:10px'><b>PHP-Fehler:</b> "
           . htmlspecialchars($e["message"]) . " (" . htmlspecialchars(basename($e["file"])) . ":" . $e["line"] . ")</div>";
    }
});
require_once "loxberry_system.php";
require_once "loxberry_web.php";

$cfgfile = "$lbpconfigdir/weenect.json";
$wcfg = json_decode(@file_get_contents($cfgfile), true) ?: [];
$envp = "LBHOMEDIR=" . escapeshellarg($lbhomedir)
      . " LBPBIN=" . escapeshellarg(dirname($lbpbindir))
      . " LBPCONFIG=" . escapeshellarg(dirname($lbpconfigdir))
      . " LBPDATA=" . escapeshellarg(dirname($lbpdatadir))
      . " LBPLOG=" . escapeshellarg(dirname($lbplogdir))
      . " LBSCONFIG=" . escapeshellarg("$lbhomedir/config/system");
$ctl = "$envp /bin/bash " . escapeshellarg("$lbpbindir/weenectctl.sh");
$py  = "$envp python3 " . escapeshellarg("$lbpbindir/weenect.py");
$msg = "";

$fields = ["username","poll_seconds","topic","home_lat","home_lon","loglevel","alarm_zone","alarm_flash_min","near_mode",
           "mqtt_host","mqtt_port","mqtt_user","mqtt_pass"];

if (($_SERVER["REQUEST_METHOD"] ?? "") === "POST") {
    $a = $_POST["action"] ?? "";
    if ($a === "save") {
        foreach ($fields as $f) { $wcfg[$f] = trim($_POST[$f] ?? ""); }
        if (($_POST["password"] ?? "") !== "") { $wcfg["password"] = $_POST["password"]; }
        $wcfg["poll_seconds"] = max(15, intval($wcfg["poll_seconds"] ?: 60));
        $wcfg["alarm_flash_min"] = intval($wcfg["alarm_flash_min"] ?: 5);
        $wcfg["alarm_max_min"] = intval($_POST["alarm_max_min"] ?? 30);
        $wcfg["alarm_prewarn_m"] = max(0, intval($_POST["alarm_prewarn_m"] ?? 30));
        $wcfg["near_m"] = max(10, intval($_POST["near_m"] ?? 60));
        $wcfg["alarm_retrigger"] = isset($_POST["alarm_retrigger"]);
        $wcfg["alarm_exit_stop"] = isset($_POST["alarm_exit_stop"]);
        $wcfg["topic"] = $wcfg["topic"] ?: "weenect";
        file_put_contents($cfgfile, json_encode($wcfg, JSON_PRETTY_PRINT | JSON_UNESCAPED_UNICODE | JSON_UNESCAPED_SLASHES));
        chmod($cfgfile, 0600);
        @unlink("$lbpdatadir/token.json");
        shell_exec("$ctl restart 2>&1");
        $msg = "Gespeichert, Daemon neu gestartet.";
    } elseif ($a === "restart") {
        $msg = shell_exec("$ctl restart 2>&1");
    } elseif ($a === "diag") {
        $msg = "Diagnose:<pre>" . htmlspecialchars(shell_exec("$py diag 2>&1")) . "</pre>";
    } elseif ($a === "cmd") {
        $out = shell_exec("$py cmd " . escapeshellarg($_POST["tracker"] ?? "") . " "
            . escapeshellarg($_POST["cmd"] ?? "") . " " . escapeshellarg($_POST["value"] ?? "") . " 2>&1");
        $msg = "Befehl: " . htmlspecialchars($out);
    }
}

$status = trim(shell_exec("$ctl status 2>&1"));
$list = null;
$zonenames = [];
if (!empty($wcfg["username"])) {
    $list = json_decode(shell_exec("$py list 2>/dev/null"), true);
}
$state = json_decode(@file_get_contents("$lbpdatadir/state.json"), true);
$ctl = json_decode(@file_get_contents("$lbpdatadir/control.json"), true) ?: [];
$armed = $ctl["armed"] ?? true;
$logtail = htmlspecialchars(shell_exec("tail -n 40 " . escapeshellarg("$lbplogdir/weenect.log") . " 2>/dev/null") ?? "");
$ip = LBSystem::get_localip();
$topic = htmlspecialchars($wcfg["topic"] ?? "weenect");
$ex = htmlspecialchars($list["trackers"][0]["slug"] ?? "meintracker");

$h = [];
foreach (array_merge($fields, ["password"]) as $f) { $h[$f] = htmlspecialchars((string)($wcfg[$f] ?? "")); }
if ($h["poll_seconds"] === "") { $h["poll_seconds"] = "60"; }
if ($h["topic"] === "") { $h["topic"] = "weenect"; }

LBWeb::lbheader("Weenect GPS Tracker", "", "");
?>
<style>
 .wn-grid{display:grid;grid-template-columns:220px 1fr;gap:6px 12px;align-items:center;max-width:900px}
 .wn-box{border:1px solid #ccc;border-radius:6px;padding:12px;margin:14px 0}
 .wn-box h3{margin-top:0}
 code,pre{background:#f4f4f4;padding:2px 4px;border-radius:3px}
 pre{padding:8px;overflow:auto;max-height:320px;font-size:12px}
 table.wn{border-collapse:collapse} table.wn td,table.wn th{border:1px solid #ddd;padding:4px 8px;text-align:left}
</style>

<?php if ($msg) echo "<p><b>" . nl2br($msg) . "</b></p>"; ?>
<p>Daemon: <b><?= $status === "running" ? "läuft" : "gestoppt" ?></b>
<form method="post" style="display:inline"><input type="hidden" name="action" value="restart">
<button data-inline="true" data-mini="true" type="submit">Neu starten</button></form></p>

<p>Alarmzonen-Automatik: <b><?= $armed ? "freigegeben" : "gesperrt" ?></b> (steuerbar aus Loxone mit <code>c=alarm&amp;v=1/0</code>)</p>

<div class="wn-box"><h3>Tracker</h3>
<?php if ($list && !empty($list["ok"])): ?>
 <table class="wn"><tr><th>Name / Topic</th><th>ID</th><th>Akku</th><th>Online</th><th>Modus</th><th>Letzte Meldung</th><th>Entf. Haus</th><th>Zonen (1 = drin)</th></tr>
 <?php foreach ($list["trackers"] as $t): ?>
  <tr><td><?= htmlspecialchars($t["name"]) ?> → <code><?= $topic ?>/<?= $t["slug"] ?>/…</code></td>
  <td><?= $t["id"] ?></td><td><?= $t["battery"] ?> %</td><td><?= $t["online"] ? "ja" : "nein" ?></td>
  <td><?= htmlspecialchars($t["mode"] ?: $t["freq_mode"]) ?></td><td><?= htmlspecialchars($t["last_message"]) ?></td>
  <td><?= isset($t["distance_home_m"]) ? $t["distance_home_m"] . " m" : "–" ?></td>
  <td><?php $zl = []; foreach (($t["zones"] ?? []) as $zn => $zi) { $zl[] = htmlspecialchars($zn) . "=" . intval($zi); $zonenames[$zn] = 1; } echo $zl ? implode(", ", $zl) : "–"; ?></td></tr>
 <?php endforeach; ?></table>
<?php elseif ($list): ?>
 <p style="color:#c00">Fehler: <?= htmlspecialchars($list["error"] ?? "unbekannt") ?></p>
<?php else: ?>
 <p>Noch keine Zugangsdaten gespeichert.</p>
<?php endif; ?>
</div>

<form method="post"><input type="hidden" name="action" value="save">
<div class="wn-box"><h3>Weenect-Konto</h3><div class="wn-grid">
 <label>E-Mail</label><input name="username" value="<?= $h["username"] ?>">
 <label>Passwort</label><input type="password" name="password" placeholder="<?= empty($wcfg["password"]) ? "" : "(gespeichert – leer lassen)" ?>">
 <label>Abfrage alle (Sekunden)</label><input name="poll_seconds" value="<?= $h["poll_seconds"] ?>">
 <label>MQTT-Basis-Topic</label><input name="topic" value="<?= $h["topic"] ?>">
 <label>Zuhause Breite / Länge</label><div><input name="home_lat" value="<?= $h["home_lat"] ?>" placeholder="46.9…" style="width:45%"> <input name="home_lon" value="<?= $h["home_lon"] ?>" placeholder="15.3…" style="width:45%"></div>
 <label>Loglevel</label><select name="loglevel"><?php foreach (["INFO","DEBUG","WARNING","ERROR"] as $l) echo "<option".(($wcfg["loglevel"]??"INFO")==$l?" selected":"").">$l</option>"; ?></select>
</div></div>

<div class="wn-box"><h3>Alarmzone → Blinken</h3>
<p>Betritt der Tracker diese Zone, startet das Blinklicht. Leer lassen = aus. Die erkannten Zonen stehen oben in der Tracker-Tabelle.</p>
<div class="wn-grid">
 <label>Zonenname</label><input name="alarm_zone" list="wn-zones" value="<?= $h["alarm_zone"] ?>" placeholder="z.B. Straße – oder * für alle Gefahrenzonen">
 <datalist id="wn-zones"><option value="*"><?php foreach (array_keys($zonenames) as $zn) echo "<option value=\"" . htmlspecialchars($zn) . "\">"; ?></datalist>
 <label>Blinkdauer je Auslösung</label><select name="alarm_flash_min"><?php foreach ([1,2,5,10,30] as $m) echo "<option value=\"$m\"" . (intval($wcfg["alarm_flash_min"] ?? 5) == $m ? " selected" : "") . ">$m min</option>"; ?></select>
 <label>Nachtriggern solange drin</label><input type="checkbox" data-role="none" name="alarm_retrigger" <?= ($wcfg["alarm_retrigger"] ?? true) ? "checked" : "" ?>>
 <label>Max. Blinkzeit pro Aufenthalt</label><select name="alarm_max_min"><?php foreach ([5=>"5 min",10=>"10 min",15=>"15 min",30=>"30 min",60=>"60 min",0=>"unbegrenzt"] as $m => $l) echo "<option value=\"$m\"" . (intval($wcfg["alarm_max_min"] ?? 30) === $m ? " selected" : "") . ">$l</option>"; ?></select>
 <label>Vorwarnung ab Abstand (m)</label><input name="alarm_prewarn_m" value="<?= intval($wcfg["alarm_prewarn_m"] ?? 30) ?>" placeholder="30 – 0 = erst in der Zone">
 <label>Schneller Modus in Zonennähe</label><select name="near_mode"><?php foreach (["" => "aus", "active" => "Active (30 s)", "active_plus" => "Active Plus (10 s)"] as $k => $l) echo "<option value=\"$k\"" . (($wcfg["near_mode"] ?? "") === $k ? " selected" : "") . ">$l</option>"; ?></select>
 <label>… ab Abstand (m)</label><input name="near_m" value="<?= intval($wcfg["near_m"] ?? 60) ?>">
 <label>Licht aus beim Verlassen</label><input type="checkbox" data-role="none" name="alarm_exit_stop" <?= ($wcfg["alarm_exit_stop"] ?? true) ? "checked" : "" ?>>
</div></div>

<div class="wn-box"><h3>MQTT (leer = LoxBerry-Broker)</h3><div class="wn-grid">
 <label>Host / Port</label><div><input name="mqtt_host" value="<?= $h["mqtt_host"] ?>" style="width:60%"> <input name="mqtt_port" value="<?= $h["mqtt_port"] ?>" style="width:30%"></div>
 <label>Benutzer / Passwort</label><div><input name="mqtt_user" value="<?= $h["mqtt_user"] ?>" style="width:45%"> <input type="password" name="mqtt_pass" value="<?= $h["mqtt_pass"] ?>" style="width:45%"></div>
</div></div>
<button type="submit" data-icon="check">Speichern</button>
</form>

<div class="wn-box"><h3>Befehl testen</h3>
<form method="post"><input type="hidden" name="action" value="cmd"><div class="wn-grid">
 <label>Tracker (Name/ID)</label><input name="tracker" value="<?= $ex ?>">
 <label>Befehl</label><select name="cmd"><option>interval</option><option>alarm</option><option>flash</option><option>light</option><option>ring</option><option>vibrate</option><option>refresh</option><option>superlive</option><option>raw</option></select>
 <label>Wert</label><input name="value" placeholder="Intervall: 0/1/5 · Licht: Minuten (0=aus)">
</div><button type="submit" data-inline="true">Senden</button></form></div>

<div class="wn-box"><h3>Loxone</h3>
<p><b>Werte (MQTT → Loxone):</b> Im MQTT Gateway <code><?= $topic ?>/#</code> abonnieren. Retained Topics pro Tracker, z.B.
<code><?= $topic ?>/<?= $ex ?>/battery</code>, <code>…/online</code>, <code>…/mode</code>, <code>…/interval_min</code>, <code>…/distance_home_m</code>, <code>…/alarm_zone</code>, <code>…/alarm_active</code>, <code>…/dist_alarm_m</code>, <code>…/zone_&lt;name&gt;</code>, <code>…/age_s</code>, <code>…/zone</code>.
Virtuelle Eingänge heißen dann <code><?= $topic ?>_<?= $ex ?>_battery</code> usw.</p>
<p><b>Befehle (Virtueller Ausgang):</b> Adresse <code>http://<?= $ip ?></code>, Befehle:</p>
<pre>Intervall (Analog 0/1/5):  /plugins/weenect/cmd.php?t=<?= $ex ?>&amp;c=interval&amp;v=&lt;v&gt;
                           0 = Eco Plus (GPS aus) · 1 = Smart (1 min) · 5 = Eco (5 min)
Automatik frei (Digital):  /plugins/weenect/cmd.php?t=<?= $ex ?>&amp;c=alarm&amp;v=&lt;v&gt;   (1 = dunkel/frei, 0 = gesperrt)
Blinken (Taster):          /plugins/weenect/cmd.php?t=<?= $ex ?>&amp;c=flash&amp;v=5    (Minuten 1/2/5/10/30, 0 = aus)
Licht dauerhaft:           /plugins/weenect/cmd.php?t=<?= $ex ?>&amp;c=light&amp;v=5
Klingeln / Vibrieren:          /plugins/weenect/cmd.php?t=<?= $ex ?>&amp;c=ring   |  c=vibrate
Position jetzt / Super-Live:   /plugins/weenect/cmd.php?t=<?= $ex ?>&amp;c=refresh |  c=superlive</pre>
<p>Alternativ per MQTT: <code><?= $topic ?>/<?= $ex ?>/cmd/interval</code> mit Payload <code>1</code>, <code>5</code> oder <code>0</code>.</p>
</div>

<form method="post"><input type="hidden" name="action" value="diag"><button data-inline="true" data-mini="true" type="submit">API-Diagnose</button></form>

<div class="wn-box"><h3>Log</h3><pre><?= $logtail ?: "(leer)" ?></pre></div>
<?php LBWeb::lbfooter(); ?>
