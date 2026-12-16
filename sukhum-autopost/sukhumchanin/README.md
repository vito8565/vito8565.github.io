# Сухумчанин · Подвижные сцены

В run_autopost.py для Stories и Reels используется [каталог анимаций](../sukhumchanin_motion.json). Оригиналы в папке [motion](motion), [контрольные суммы SHA-256](motion/SHA256SUMS), 5 секунд, исходный звук. Панель прогноза занимает отдельные верхние 480 пикселей. Имена команд и файла истории сохранены для совместимости.

- [rain · cafe](motion/sc_rain_2_live.mp4)
- [overcast · lighthouse](motion/sc_overcast_1_live.mp4)
- [cool_clear · botanical](motion/sc_cool_1_live.mp4)
- [cold · cafe](motion/sc_cold_1_live.mp4)
- [wind · lighthouse](motion/sc_wind_1_live.mp4)
- [downpour · colonnade](motion/sc_downpour_1_live.mp4)
- [storm · lighthouse](motion/sc_storm_1_live.mp4)
- [snow · city_view](motion/sc_snow_1_live.mp4)
- [fog · promenade](motion/sc_fog_1_live.mp4)
- [warm_sun · beach](motion/sc_warm_1_live.mp4)

## Исходные сцены

[Каталог](../sukhumchanin_library.json) содержит 20 вертикальных MP4 для 10 погодных категорий. Формат H.264, 432 × 768, 24 кадра/с, 10 секунд без звука. Движутся атмосферные эффекты, поза героя постоянна. Погодные данные и звук добавляются при сборке выпуска.

![Сцены по порядку каталога](preview.jpg)

Ключи имеют префикс sc_ для отдельного учёта повторов. Поле job_id пустое, так как ролики собраны локально. 