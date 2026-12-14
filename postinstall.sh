#!/bin/bash
# Argumente laut LoxBerry: $1 tempfolder $2 pluginname $3 pluginfolder $4 version $5 lbhomedir
PCONFIG=$LBPCONFIG/$3
PDATA=$LBPDATA/$3
mkdir -p "$PDATA" "$LBPLOG/$3"
if [ -f /tmp/$1_weenect.json ]; then
  echo "<INFO> Stelle bestehende Konfiguration wieder her"
  cp -f /tmp/$1_weenect.json "$PCONFIG/weenect.json"
  rm -f /tmp/$1_weenect.json
fi
chmod 600 "$PCONFIG/weenect.json"
chmod +x $LBPBIN/$3/*.sh $LBPBIN/$3/*.py
/bin/bash $LBPBIN/$3/weenectctl.sh restart
echo "<OK> Weenect-Daemon gestartet"
exit 0
