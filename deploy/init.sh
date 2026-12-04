#!/bin/sh
set -eu
MYSQL_PWD="$MYSQL_ROOT_PASSWORD" mysql -u root <<SQL
CREATE USER 'canal'@'%' IDENTIFIED WITH mysql_native_password BY '${CDC_PASSWORD}';
GRANT SELECT ON pickbuddy.* TO 'canal'@'%';
GRANT REPLICATION SLAVE, REPLICATION CLIENT ON *.* TO 'canal'@'%';
SQL
