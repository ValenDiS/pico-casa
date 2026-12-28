# pico-casa

Automatizaciones de casa con Raspberry Pi Pico W, controladas por Telegram.

- `/pc`: prende la PC por Wake-on-LAN · `/tv`: prende la TV
- `/consola`: prende la PC y la TV, y la PC abre Steam Big Picture solo en la TV (necesita el programa "Modo Consola" en la PC, que pregunta por UDP al puerto 5556)
- LED: apagado si Hermes está caído, fijo si está online, titila si además juega Boca
- Telegram avisa cuando Hermes se cae o la PC se prende
- Puente ADB para el Fire TV (puertos 5555 TCP y 5556 UDP): la app FTV Keeper del Fire TV se conecta acá para relanzar Shizuku, porque Amazon bloquea el ADB local desde las apps. `/estado` muestra si está escuchando.

## Archivos
- `main.py`: arranque mínimo. Se instala una sola vez a mano y no se actualiza.
  Carga `nucleo.py` y, si una versión nueva no logra hablar con Telegram en 2 arranques, vuelve sola a la anterior.
- `nucleo.py`: WiFi, Telegram, `/update` y autorreparación (watchdog de 30 s, reinicio si Telegram o el WiFi fallan, reinicio diario a las 5).
- `app.py`: PC, TV, Hermes, Boca, puente ADB del Fire TV.
- `config.py`: claves. Solo en la Pico, nunca se sube.

`/update` baja `app.py` y `nucleo.py` de este repo e instala lo que cambió.

Comandos: `/pc` `/tv` `/consola` `/estado` `/boca` `/log` `/salud` `/update` `/rollback` `/rollback nucleo` `/reset` `/ayuda`
