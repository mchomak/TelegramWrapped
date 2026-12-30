# Проверенное происхождение UI

Локальный `src/telegram_wrapped/ui/style.css` адаптирует design tokens из `vendor/TelAnalysis/frontend/src/index.css`. Checkout и upstream LICENSE зафиксированы в audit; файл `src/telegram_wrapped/ui/TELANALYSIS_LICENSE.txt` сохраняет точное MIT уведомление. Токены адаптированы, React/TypeScript компоненты или backend TelAnalysis не копировались. UI использует системные шрифты и не грузит внешние ресурсы.

Проверенный в audit commit: `89d5f9ac7933fc803da2bcf4bc269476ccf2c26a`. Лицензии всех upstream npm транзитивных зависимостей повторно не проверялись, поскольку зависимости UI в проект не добавлялись. Интерфейс реализован на Python stdlib HTTP server, HTML, CSS и JS.
