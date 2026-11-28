# Sekiro FPS Unlock
![Окно программы](image.png)

Маленькая программа с окном, которая снимает лимит **60 FPS** в *Sekiro: Shadows Die Twice*.
Делает только это (и, по желанию, убирает рамку у оконного режима). Файлы игры не меняет:
значение правится в памяти запущенной игры и пропадает вместе с ней.

*A tiny GUI tool that removes the 60 FPS cap in Sekiro: Shadows Die Twice. Windows only, pure Python, no dependencies. English notes at the bottom.*

## Возможности

- Лимит от 30 до 360 FPS: ползунок и пресеты (60 / 90 / 120 / 144 / 165 / 240)
- Подключается к игре сама, как только та запущена; выбранное значение запоминается
- Кнопка «Запустить Sekiro» (через Steam)
- Убирает заголовок и рамку окна игры, чтобы «Окно» выглядело как полный экран
- Лог для диагностики: `%APPDATA%\SekiroFpsUnlock\log.txt`
- Только стандартная библиотека Python, без зависимостей

## Установка

Нужны Windows 10/11 (64 бит) и [Python 3.8+](https://www.python.org/downloads/)
(при установке включи галочку **Add python.exe to PATH**).

1. Скачай репозиторий (**Code → Download ZIP**) и распакуй.
2. Запусти `install.bat`. Он скопирует программу в `%LOCALAPPDATA%\SekiroFpsUnlock`
   и создаст ярлык **Sekiro FPS Unlock** на рабочем столе.
3. Запускай программу ярлыком, а потом игру.

Без установки: `python sekiro_fps_unlock.py`.
Один файл `.exe` без Python можно собрать скриптом `build_exe.bat` (нужен PyInstaller, поставится сам).

## Как пользоваться

1. Запусти программу (согласись на права администратора: они нужны, чтобы менять память игры).
2. Запусти Sekiro. Статус сменится на **«Подключено · лимит … FPS»**.
3. Выбери FPS ползунком или пресетом, изменение применяется сразу.

Лимит действует только пока программа открыта. Окно можно свернуть.

## Если FPS не поднимается выше 60

Программа здесь ни при чём, если сам лимит работает (например, 30 применяется). Проверь:

- **Частота монитора.** На экране 60 Гц больше 60 кадров не покажет.
- **Режим экрана.** В «Полный экран» игра привязывается к частоте монитора.
  Выбери в настройках игры **«Окно»**, а рамку убери переключателем в программе.
- **V-Sync в драйвере** (NVIDIA: Панель управления → Управление параметрами 3D →
  `sekiro.exe` → Вертикальный синхроимпульс → Выкл.).

Если статус висит на «Жду, пока игра загрузится…» дольше минуты после входа в меню,
лимит не нашёлся: открой `log.txt` и приложи его к issue.

## Как это работает

Игра хранит время кадра как float `1/60` в инструкции `mov dword ptr [rbx+18h], 3C888889h`.
Программа находит эту инструкцию в памяти `sekiro.exe` по сигнатуре
(`[88|89|90] 88 88 3C 4C 89 AB`, запасной вариант: `C7 43 ?? ?? ?? ?? ?? 4C 89 AB`)
и подменяет число на `1 / нужный_fps`. Поиск идёт через WinAPI
(`ReadProcessMemory` / `WriteProcessMemory`), никаких DLL в игру не внедряется.
Рамка окна убирается через `SetWindowLongPtr` + `SetWindowPos`.

## Безопасность и ограничения

- Используй **только в одиночной игре**. В Sekiro нет античита, но правка памяти чужого процесса
  всегда на твой риск.
- Антивирусы иногда ругаются на любые программы, которые пишут в память других процессов
  (особенно на `.exe`, собранный PyInstaller). Исходный код открыт и умещается в один файл.
- Выше ~60 FPS у игры бывают мелкие баги физики и анимаций (так сделана сама игра).
- Проверено на Steam-версии игры. После крупных обновлений сигнатура может перестать подходить:
  открой issue и приложи `log.txt`.
- Проект не связан с FromSoftware, Activision и Valve. Sekiro — торговая марка её правообладателей.

## Благодарности

Сигнатуры взяты из открытого проекта
[SekiroFpsUnlockAndMore](https://github.com/uberhalit/SekiroFpsUnlockAndMore) (uberhalit, MIT).
Если нужен полнофункциональный инструмент (FOV, скорость игры, смерти и т. д.), смотри его.

## Лицензия

[MIT](LICENSE)

---

## English

Windows-only, pure-Python (tkinter) GUI that patches the frame-time constant in a running
`sekiro.exe` to lift the 60 FPS cap. Run `install.bat` (needs Python 3.8+ on PATH), then start the
shortcut and the game. Single-player use only, at your own risk. The memory signature comes from
[uberhalit/SekiroFpsUnlockAndMore](https://github.com/uberhalit/SekiroFpsUnlockAndMore) (MIT).
If the frame rate stays at 60, check your monitor refresh rate, use windowed mode and turn V-Sync off
in the driver. Logs: `%APPDATA%\SekiroFpsUnlock\log.txt`.
