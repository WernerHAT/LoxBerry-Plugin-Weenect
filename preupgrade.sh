#!/bin/bash
cp -f $LBPCONFIG/$3/weenect.json /tmp/$1_weenect.json 2>/dev/null
/bin/bash $LBPBIN/$3/weenectctl.sh stop 2>/dev/null
exit 0
