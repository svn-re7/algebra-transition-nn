# Проверка равносильности алгебраических переходов

Самостоятельная работа по курсу «Введение в нейронные сети». Модель получает две алгебраические записи и действующее условие. SymPy вычисляет эталонный ответ, сравнивая множества решений. Эксперимент охватывает квадратные и дробно-рациональные уравнения и линейные неравенства.

## Данные

[Датасет CSV](data/dataset.csv) содержит 7 200 синтетических примеров на 90 структурных формах. Разбиение по формам даёт 3 840 примеров для обучения, 960 для валидации и 2 400 для теста. В контрастной паре формулы одинаковы, а изменение условия меняет правильный ответ.

В [каталоге форм](data/forms.json) приведены ссылки на учебные источники, в [файле эталонов](data/oracle.jsonl) — точные множества решений, в [сводке данных](data/audit.json) — численность и SHA-256. Примеры создаёт [генератор](algebra_nn/data/generate.py) с начальным значением 61121. В [data/lr8](data/lr8/) лежат числовые таблицы, использованные нейросимулятором.

## Результаты

На тесте из 900 контрастных пар пара засчитывается, если верно оценены обе её записи. Пороги выбраны по валидационной выборке.

| Модель | Верных пар | Доля верных пар |
| --- | ---: | ---: |
| Базовый персептрон в нейросимуляторе | 4 / 900 | 0,44% |
| Персептрон с признаками условий в нейросимуляторе | 59 / 900 | 6,56% |
| GRU в Python | 489 / 900 | 54,33% |

Признаки условий дали прирост 6,11 процентного пункта по верным парам. Доля ошибочно принятых переходов у персептрона выросла с 21,00% до 29,50%. [Итоговые метрики](results/evaluation/overall.csv), [метрики по разделам](results/evaluation/by_section.csv) и [результаты замораживания](results/freeze/) доступны вместе с сохранёнными прогнозами в [results](results/).

## Как запустить

Команды выполняются из корня репозитория в Python 3.12. Для этих шагов нейросимулятор не нужен.

```bash
python -m pip install -r requirements.txt
python -m pytest -q
python -m algebra_nn.evaluate --require-lr8 --output runs/evaluation
```

Пересчёт использует опубликованные прогнозы и сохраняет свои метрики в `runs/evaluation`. Чтобы пересоздать исходный датасет и обучить GRU в Python, выполните команды ниже.

```bash
python -m algebra_nn.data.generate --output runs/data
python -m algebra_nn.models.train --dataset runs/data/dataset.csv --model gru --output runs/python
```

Для полного прогона с обучением обоих персептронов нужен Windows с рабочим столом, PowerShell 7, настольный Microsoft Excel и нейросимулятор `LR8.exe` из практикума курса. Поместите полученный отдельно `LR8.exe` в подпапку `local-simulator/` и запустите `python -m algebra_nn.run_experiment`. Полный прогон обновит файлы в `data/` и `results/`. При переобучении нейросимулятор использует случайные начальные веса, а зафиксированные метрики можно пересчитать из опубликованных прогнозов.

## Файлы репозитория

### Код эксперимента

| Файл | Назначение |
| --- | --- |
| [algebra_nn/__init__.py](algebra_nn/__init__.py) | объявление пакета эксперимента |
| [algebra_nn/data/__init__.py](algebra_nn/data/__init__.py) | объявление пакета генерации и разметки данных |
| [algebra_nn/data/catalog.py](algebra_nn/data/catalog.py) | шаблоны алгебраических переходов и ключи структурных форм |
| [algebra_nn/data/generate.py](algebra_nn/data/generate.py) | генерация пар, разбиение по формам и сохранение датасета |
| [algebra_nn/data/oracle.py](algebra_nn/data/oracle.py) | точное сравнение множеств решений и расчёт эталонной метки в SymPy |
| [algebra_nn/encoding.py](algebra_nn/encoding.py) | кодирование символов и вычисление 11 признаков условий |
| [algebra_nn/evaluate.py](algebra_nn/evaluate.py) | пересчёт тестовых метрик, бутстрэп по формам и построение графиков |
| [algebra_nn/export_lr8.py](algebra_nn/export_lr8.py) | выгрузка числовых входов и идентификаторов для нейросимулятора |
| [algebra_nn/freeze.py](algebra_nn/freeze.py) | отбор пар для замораживания, сопоставление оценок и построение графиков |
| [algebra_nn/io.py](algebra_nn/io.py) | общие функции чтения и записи CSV и JSON |
| [algebra_nn/metrics.py](algebra_nn/metrics.py) | выбор порога по валидации и расчёт метрик по строкам и парам |
| [algebra_nn/models/__init__.py](algebra_nn/models/__init__.py) | объявление пакета моделей PyTorch |
| [algebra_nn/models/networks.py](algebra_nn/models/networks.py) | архитектуры справочных персептронов и символьной GRU |
| [algebra_nn/models/train.py](algebra_nn/models/train.py) | обучение в PyTorch, выбор эпохи и сохранение прогнозов и весов |
| [algebra_nn/run_experiment.py](algebra_nn/run_experiment.py) | полный запуск эксперимента по шагам и проверка тестами |
| [simulator/excel_bridge.ps1](simulator/excel_bridge.ps1) | обмен таблицами с настольным Excel при работе с нейросимулятором |
| [simulator/lr8_win32.py](simulator/lr8_win32.py) | вспомогательные вызовы Win32 для управления окном нейросимулятора |
| [simulator/run_lr8.py](simulator/run_lr8.py) | автоматизация обучения, проверки и выгрузки результатов нейросимулятора |

### Датасет и эталонная разметка

| Файл | Назначение |
| --- | --- |
| [data/audit.json](data/audit.json) | объёмы выборок, проверки генерации и SHA-256 датасета |
| [data/dataset.csv](data/dataset.csv) | 7 200 примеров с формулами, условиями, метками и идентификаторами |
| [data/forms.json](data/forms.json) | 90 структурных форм, их шаблоны, части выборки и учебные источники |
| [data/oracle.jsonl](data/oracle.jsonl) | точные множества решений и исключённые знаменателями значения |

### Входные таблицы нейросимулятора

| Файл | Назначение |
| --- | --- |
| [data/lr8/mlp_raw/example_ids_freeze.txt](data/lr8/mlp_raw/example_ids_freeze.txt) | идентификаторы строк выборки для замораживания в порядке таблицы |
| [data/lr8/mlp_raw/example_ids_test.txt](data/lr8/mlp_raw/example_ids_test.txt) | идентификаторы строк тестовой выборки в порядке таблицы |
| [data/lr8/mlp_raw/example_ids_train.txt](data/lr8/mlp_raw/example_ids_train.txt) | идентификаторы строк обучающей выборки в порядке таблицы |
| [data/lr8/mlp_raw/example_ids_val.txt](data/lr8/mlp_raw/example_ids_val.txt) | идентификаторы строк валидационной выборки в порядке таблицы |
| [data/lr8/mlp_raw/freeze.csv](data/lr8/mlp_raw/freeze.csv) | числовой экспорт входов и меток выборки для замораживания |
| [data/lr8/mlp_raw/freeze.xlsx](data/lr8/mlp_raw/freeze.xlsx) | таблица Excel с входами и метками выборки для замораживания для нейросимулятора |
| [data/lr8/mlp_raw/test.csv](data/lr8/mlp_raw/test.csv) | числовой экспорт входов и меток тестовой выборки |
| [data/lr8/mlp_raw/test.xlsx](data/lr8/mlp_raw/test.xlsx) | таблица Excel с входами и метками тестовой выборки для нейросимулятора |
| [data/lr8/mlp_raw/train.csv](data/lr8/mlp_raw/train.csv) | числовой экспорт входов и меток обучающей выборки |
| [data/lr8/mlp_raw/train.xlsx](data/lr8/mlp_raw/train.xlsx) | таблица Excel с входами и метками обучающей выборки для нейросимулятора |
| [data/lr8/mlp_raw/val.csv](data/lr8/mlp_raw/val.csv) | числовой экспорт входов и меток валидационной выборки |
| [data/lr8/mlp_raw/val.xlsx](data/lr8/mlp_raw/val.xlsx) | таблица Excel с входами и метками валидационной выборки для нейросимулятора |
| [data/lr8/mlp_structured/example_ids_freeze.txt](data/lr8/mlp_structured/example_ids_freeze.txt) | идентификаторы строк выборки для замораживания в порядке таблицы |
| [data/lr8/mlp_structured/example_ids_test.txt](data/lr8/mlp_structured/example_ids_test.txt) | идентификаторы строк тестовой выборки в порядке таблицы |
| [data/lr8/mlp_structured/example_ids_train.txt](data/lr8/mlp_structured/example_ids_train.txt) | идентификаторы строк обучающей выборки в порядке таблицы |
| [data/lr8/mlp_structured/example_ids_val.txt](data/lr8/mlp_structured/example_ids_val.txt) | идентификаторы строк валидационной выборки в порядке таблицы |
| [data/lr8/mlp_structured/freeze.csv](data/lr8/mlp_structured/freeze.csv) | числовой экспорт входов и меток выборки для замораживания |
| [data/lr8/mlp_structured/freeze.xlsx](data/lr8/mlp_structured/freeze.xlsx) | таблица Excel с входами и метками выборки для замораживания для нейросимулятора |
| [data/lr8/mlp_structured/test.csv](data/lr8/mlp_structured/test.csv) | числовой экспорт входов и меток тестовой выборки |
| [data/lr8/mlp_structured/test.xlsx](data/lr8/mlp_structured/test.xlsx) | таблица Excel с входами и метками тестовой выборки для нейросимулятора |
| [data/lr8/mlp_structured/train.csv](data/lr8/mlp_structured/train.csv) | числовой экспорт входов и меток обучающей выборки |
| [data/lr8/mlp_structured/train.xlsx](data/lr8/mlp_structured/train.xlsx) | таблица Excel с входами и метками обучающей выборки для нейросимулятора |
| [data/lr8/mlp_structured/val.csv](data/lr8/mlp_structured/val.csv) | числовой экспорт входов и меток валидационной выборки |
| [data/lr8/mlp_structured/val.xlsx](data/lr8/mlp_structured/val.xlsx) | таблица Excel с входами и метками валидационной выборки для нейросимулятора |

### Метрики и графики общего теста

| Файл | Назначение |
| --- | --- |
| [results/evaluation/by_form.csv](results/evaluation/by_form.csv) | тестовые метрики отдельно для каждой структурной формы |
| [results/evaluation/by_section.csv](results/evaluation/by_section.csv) | тестовые метрики отдельно для каждого раздела алгебры |
| [results/evaluation/data_profile.json](results/evaluation/data_profile.json) | сводка данных и проверка простого прогноза по разделу и условию |
| [results/evaluation/error_examples.csv](results/evaluation/error_examples.csv) | наиболее уверенные ошибки моделей с эталонными решениями |
| [results/evaluation/learning_curves.png](results/evaluation/learning_curves.png) | кривые потерь моделей, обученных в Python |
| [results/evaluation/overall.csv](results/evaluation/overall.csv) | сводные метрики и числа ошибок каждой модели на общем тесте |
| [results/evaluation/summary.json](results/evaluation/summary.json) | пороги, сводные метрики и доверительные интервалы разницы персептронов |
| [results/evaluation/test_errors.png](results/evaluation/test_errors.png) | график ложного принятия и ложного отклонения на тесте |
| [results/evaluation/test_predictions.csv](results/evaluation/test_predictions.csv) | оценки, пороги и вердикты моделей по каждому тестовому примеру |

### Исследование методом замораживания

| Файл | Назначение |
| --- | --- |
| [results/freeze/cases.csv](results/freeze/cases.csv) | 18 примеров для замораживания с указанием изменяемого символа |
| [results/freeze/inequality.png](results/freeze/inequality.png) | графики замораживания для линейных неравенств |
| [results/freeze/measurements.csv](results/freeze/measurements.csv) | оценки, пороги и вердикты персептронов для выбранных пар |
| [results/freeze/quadratic.png](results/freeze/quadratic.png) | графики замораживания для квадратных уравнений |
| [results/freeze/rational.png](results/freeze/rational.png) | графики замораживания для дробно-рациональных уравнений |

### Сохранённые модели и прогнозы

| Файл | Назначение |
| --- | --- |
| [results/lr8/mlp_raw/config.json](results/lr8/mlp_raw/config.json) | конфигурация обучения, версия данных и контрольные суммы артефактов |
| [results/lr8/mlp_raw/freeze_scores.csv](results/lr8/mlp_raw/freeze_scores.csv) | оценки сети на примерах замораживания |
| [results/lr8/mlp_raw/predictions.csv](results/lr8/mlp_raw/predictions.csv) | выходные оценки сети для валидации и теста |
| [results/lr8/mlp_raw/trained.nnp](results/lr8/mlp_raw/trained.nnp) | сохранённый обученный проект нейросимулятора |
| [results/lr8/mlp_raw/training_curve.png](results/lr8/mlp_raw/training_curve.png) | график ошибки при обучении в нейросимуляторе |
| [results/lr8/mlp_structured/config.json](results/lr8/mlp_structured/config.json) | конфигурация обучения, версия данных и контрольные суммы артефактов |
| [results/lr8/mlp_structured/freeze_scores.csv](results/lr8/mlp_structured/freeze_scores.csv) | оценки сети на примерах замораживания |
| [results/lr8/mlp_structured/predictions.csv](results/lr8/mlp_structured/predictions.csv) | выходные оценки сети для валидации и теста |
| [results/lr8/mlp_structured/trained.nnp](results/lr8/mlp_structured/trained.nnp) | сохранённый обученный проект нейросимулятора |
| [results/lr8/mlp_structured/training_curve.png](results/lr8/mlp_structured/training_curve.png) | график ошибки при обучении в нейросимуляторе |
| [results/python/gru/config.json](results/python/gru/config.json) | архитектура, настройки обучения, выбранная эпоха и порог |
| [results/python/gru/predictions.csv](results/python/gru/predictions.csv) | выходные оценки сети для валидации и теста |
| [results/python/gru/training.csv](results/python/gru/training.csv) | потери и парная метрика по эпохам |
| [results/python/gru/weights.pt](results/python/gru/weights.pt) | сохранённые веса PyTorch выбранной эпохи |
| [results/python/mlp_raw/config.json](results/python/mlp_raw/config.json) | архитектура, настройки обучения, выбранная эпоха и порог |
| [results/python/mlp_raw/predictions.csv](results/python/mlp_raw/predictions.csv) | выходные оценки сети для валидации и теста |
| [results/python/mlp_raw/training.csv](results/python/mlp_raw/training.csv) | потери и парная метрика по эпохам |
| [results/python/mlp_raw/weights.pt](results/python/mlp_raw/weights.pt) | сохранённые веса PyTorch выбранной эпохи |
| [results/python/mlp_structured/config.json](results/python/mlp_structured/config.json) | архитектура, настройки обучения, выбранная эпоха и порог |
| [results/python/mlp_structured/predictions.csv](results/python/mlp_structured/predictions.csv) | выходные оценки сети для валидации и теста |
| [results/python/mlp_structured/training.csv](results/python/mlp_structured/training.csv) | потери и парная метрика по эпохам |
| [results/python/mlp_structured/weights.pt](results/python/mlp_structured/weights.pt) | сохранённые веса PyTorch выбранной эпохи |

### Тесты

| Файл | Назначение |
| --- | --- |
| [tests/test_dataset.py](tests/test_dataset.py) | проверка символьного эталона и целостности датасета |
| [tests/test_encoding_metrics.py](tests/test_encoding_metrics.py) | проверка кодирования, экспорта, порогов и расчёта метрик |

### Документация и настройки

| Файл | Назначение |
| --- | --- |
| [.gitattributes](.gitattributes) | правила Git, сохраняющие байты данных и результатов |
| [.gitignore](.gitignore) | исключения для окружения, временных файлов и локального нейросимулятора |
| [README.md](README.md) | описание эксперимента, результаты, команды запуска и список файлов |
| [requirements.txt](requirements.txt) | зафиксированные версии зависимостей Python |
