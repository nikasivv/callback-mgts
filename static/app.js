const $ = s => document.querySelector(s);

let page = 'overview',
    state = null,
    rows = [],
    search = '',
    filter = 'all',
    showRef = false,
    selected = null,
    parallelChoice = 1,
    launching = false,
    polling = false;

const esc = v => String(v ?? '').replace(/[&<>"']/g, c => ({
    '&': '&amp;',
    '<': '&lt;',
    '>': '&gt;',
    '"': '&quot;',
    "'": '&#39;'
}[c]));

const pct = v => v == null ? '—' : (v * 100).toFixed(1) + '%';

const cls = k => state?.classes[k] || '—';

const types = {
    TKSH: 'ТКШ',
    RSH: 'РЩ',
    unknown: 'Не определён'
};

const states = {
    pending: 'Ожидает',
    processing: 'Обработка',
    done: 'Готово',
    error: 'Ошибка'
};

const names = {
    overview: 'Обзор',
    run: 'Обработка',
    registry: 'Реестр',
    quality: 'Качество ИИ'
};

const badge = (t, c = '') => `
    <span class="pill ${c}">${esc(t)}</span>
`;

const kpi = (n, v, sub = '', c = '') => `
    <div class="card">
        <div class="muted">${esc(n)}</div>
        <div class="kpi ${c}">${esc(v)}</div>
        <small>${esc(sub)}</small>
    </div>
`;

const bar = (n, v, max) => `
    <div class="barrow">
        <span>${esc(n)}</span>
        <div class="progress">
            <i style="width:${max ? Math.min(100, v / max * 100) : 0}%"></i>
        </div>
        <b>${v}</b>
    </div>
`;

const head = (h, p, action = '') => `
    <div class="pagehead">
        <div>
            <h1>${h}</h1>
            <div class="muted">${p}</div>
        </div>
        ${action}
    </div>
`;

const exportBtn = `
    <div class="actions">
        <a class="button secondary" href="/api/export.xlsx">Excel</a>
        <a class="button outline" href="/api/export">CSV</a>
    </div>
`;

function toast(t) {
    $('#toast').textContent = t;
    $('#toast').style.display = 'block';

    clearTimeout(window.tt);

    window.tt = setTimeout(
        () => $('#toast').style.display = 'none',
        4500
    );
}

async function api(url, opt) {
    const r = await fetch(url, opt);

    if (!r.ok) {
        let msg;

        try {
            msg = (await r.json()).detail;
        } catch {}

        throw Error(
            typeof msg === 'string' ? msg : r.statusText
        );
    }

    return r.json();
}

async function refresh(render = true) {
    try {
        [state, rows] = await Promise.all([
            api('/api/status'),
            api('/api/results')
        ]);

        if (state.job.running && Number.isInteger(state.job.parallel)) {
            parallelChoice = state.job.parallel;
        }

        $('#connection').outerHTML = `
            <div id="connection"
                 class="pill ${state.configured ? 'good' : 'warn'}">
                ${state.configured
                    ? 'Модель настроена'
                    : 'API-ключ не задан'}
            </div>
        `;

        if (render) draw();

    } catch (e) {
        toast(e.message);
    }
}

function go(p) {
    page = p;

    document.querySelectorAll('nav button').forEach(x =>
        x.classList.toggle('active', x.dataset.page === p)
    );

    $('#crumb').textContent = names[p];

    draw();
}

document.querySelectorAll('nav button').forEach(b =>
    b.onclick = () => go(b.dataset.page)
);

function draw() {
    if (!state) return;

    let m = state.metrics;
    const c = $('#content');

    if (page === 'overview') {
        let ref = {};

        for (const r of rows) {
            if (r.reference_class) {
                ref[r.reference_class] =
                    (ref[r.reference_class] || 0) + 1;
            }
        }

        c.innerHTML = head(
            'Обзор инфраструктуры',
            'Автоматизированный визуальный контроль оборудования МГТС',
            exportBtn
        ) + `
            <div class="hero">
                <div>
                    <h2>От фотографии к решению</h2>
                    <p>
                        Пакетный анализ ТКШ и РЩ, выявление повреждений
                        и подготовка перечня объектов для проверки
                        специалистом.
                    </p>
                </div>

                <button class="primary" onclick="go('run')">
                    Начать обработку
                </button>
            </div>

            <div class="grid four">
                ${kpi(
                    'Фотографии',
                    m.total,
                    m.labeled + ' с эталонной разметкой'
                )}

                ${kpi(
                    'Обработано ИИ',
                    m.processed + ' / ' + m.total,
                    'Успешные ответы модели',
                    'blue-text'
                )}

                ${kpi(
                    'Повреждены по ИИ',
                    m.predicted_damaged,
                    'По фактическим прогнозам',
                    'red'
                )}

                ${kpi(
                    'В норме по ИИ',
                    m.predicted_normal,
                    'По видимым признакам',
                    'green'
                )}
            </div>

            <div class="grid two section">
                <div class="card">
                    <h2>Ход обследования</h2>

                    <div class="split">
                        <span>Завершено</span>
                        <b>${m.processed + m.failed} / ${m.total}</b>
                    </div>

                    <div class="progress">
                        <i style="width:${
                            (m.processed + m.failed) /
                            Math.max(1, m.total) * 100
                        }%"></i>
                    </div>

                    ${bar('Успешно', m.processed, m.total)}
                    ${bar('Ошибки', m.failed, m.total)}
                    ${bar('Ожидают', m.pending, m.total)}
                    ${bar('В обработке', m.processing, m.total)}

                    <small>
                        Ошибки API не считаются успешным анализом.
                    </small>
                </div>

                <div class="card">
                    <h2>Эталонный набор МГТС</h2>

                    ${Object.entries(ref).map(([k, v]) =>
                        bar(
                            cls(k),
                            v,
                            Math.max(...Object.values(ref))
                        )
                    ).join('')}

                    <small>
                        Это разметка заказчика, не результат ИИ.
                    </small>
                </div>
            </div>

            <div class="card section">
                <div class="split">
                    <h2>Последние результаты</h2>

                    <button class="outline" onclick="go('registry')">
                        Весь реестр
                    </button>
                </div>

                ${table(
                    rows.filter(r => r.state === 'done').slice(-5),
                    false
                )}
            </div>
        `;
    }

    else if (page === 'run') {
        let j = state.job;

        c.innerHTML = head(
            'Пакетная обработка',
            'Обработайте все фотографии, включая новые загрузки.'
        ) + `
            <div class="grid two">
                <div class="card">
                    <h2>Источник данных</h2>

                    <div class="notice">
                        Загрузите фотографии оборудования или используйте ранее импортированный набор МГТС.
                        Исходные эталонные ответы отделены
                        от запросов модели.
                    </div>

                    <div class="upload">
                        <h3>Дополнительные изображения и архивы</h3>

                        <p class="muted">
                            JPG, PNG, WEBP до 25 МБ · ZIP до 120 МБ
                        </p>

                        <input
                            id="files"
                            type="file"
                            multiple
                            accept="image/*,.zip"
                        >

                        <div style="margin-top:12px">
                            <button
                                class="secondary"
                                onclick="upload()"
                                ${j.running || launching ? 'disabled' : ''}
                            >
                                Добавить в реестр
                            </button>
                        </div>
                    </div>
                </div>

                <div class="card">
                    <h2>Модель и запуск</h2>

                    <p>
                        Провайдер: <b>${esc(state.provider)}</b>
                        <br>
                        Модель: <b>${esc(state.model)}</b>
                    </p>

                    ${state.configured
                        ? `
                            <div class="notice">
                                Ключ настроен на сервере.
                                Фотографии будут переданы выбранному
                                API при запуске.
                            </div>
                        `
                        : `
                            <div class="notice warnbox">
                                Для реального анализа укажите
                                VLM_API_KEY в файле .env,
                                затем перезапустите сервер.
                                Без ключа прогнозы не создаются.
                            </div>
                        `
                    }

                    <label>
                        Параллельных запросов

                        <select
                            id="parallel"
                            onchange="parallelChoice=Number(this.value)"
                            ${j.running || launching ? 'disabled' : ''}
                        >
                            ${[1, 3, 5, 10].map(n => `
                                <option
                                    value="${n}"
                                    ${parallelChoice === n
                                        ? 'selected'
                                        : ''}
                                >
                                    ${n}
                                </option>
                            `).join('')}
                        </select>
                    </label>

                    <div class="actions section">
                        <button
                            class="primary"
                            onclick="start('pending')"
                            ${!state.configured || j.running || launching
                                ? 'disabled'
                                : ''}
                        >
                            ${j.running
                                ? 'Обработка идёт…'
                                : 'Обработать ожидающие и ошибки'}
                        </button>

                        <button
                            class="outline"
                            onclick="start('all')"
                            ${!state.configured || j.running || launching
                                ? 'disabled'
                                : ''}
                        >
                            Повторить весь набор
                        </button>
                    </div>

                    <p class="note">
                        Платные запросы возможны.
                        Повторный прогон заменяет прежние
                        прогнозы выбранных фото.
                    </p>
                </div>
            </div>

            <div class="card section">
                <div class="split">
                    <h2>Прогресс выполнения</h2>

                    ${badge(
                        j.running
                            ? 'В работе'
                            : j.finished
                                ? 'Завершено'
                                : 'Ожидание',
                        j.running ? 'blue' : ''
                    )}
                </div>

                <div class="kpi">
                    ${m.processed + m.failed} / ${m.total}
                </div>

                <div class="progress">
                    <i style="width:${
                        (m.processed + m.failed) /
                        Math.max(1, m.total) * 100
                    }%"></i>
                </div>

                <div class="grid four section">
                    ${kpi('Успешно', m.processed)}
                    ${kpi('Ошибки', m.failed)}
                    ${kpi('В обработке', m.processing)}
                    ${kpi('Ожидают', m.pending)}
                </div>

                <p class="note">
                    Результаты записываются по мере выполнения.
                    При временной ошибке API предусмотрено
                    до трёх попыток.
                </p>
            </div>
        `;
    }

    else if (page === 'registry') {
        c.innerHTML = head(
            'Реестр обследования',
            'Фотографии, выводы модели и рекомендации специалисту.',
            exportBtn
        ) + `
            <div class="card">
                <div class="toolbar">
                    <input
                        id="search"
                        type="search"
                        placeholder="Поиск по имени или описанию"
                        value="${esc(search)}"
                        oninput="search=this.value;drawTable()"
                    >

                    <select
                        id="filter"
                        onchange="filter=this.value;drawTable()"
                    >
                        ${[
                            ['all', 'Все фото'],
                            ['damaged', 'Повреждены по ИИ'],
                            ['repair', 'Рекомендация: ремонт'],
                            ['inspection', 'Рекомендация: проверка'],
                            ['normal', 'В норме по ИИ'],
                            ['unknown', 'Не определено'],
                            ['pending', 'Ожидают'],
                            ['error', 'Ошибки API'],
                            ['mismatch', 'Расхождения с эталоном']
                        ].map(([v, l]) => `
                            <option
                                value="${v}"
                                ${filter === v ? 'selected' : ''}
                            >
                                ${l}
                            </option>
                        `).join('')}
                    </select>

                    <label>
                        <input
                            type="checkbox"
                            ${showRef ? 'checked' : ''}
                            onchange="showRef=this.checked;drawTable()"
                        >
                        Эталон
                    </label>
                </div>

                <div id="registryTable"></div>
            </div>
        `;

        drawTable();
    }

    else {
        let labeled = m.evaluated;

        c.innerHTML = head(
            'Качество распознавания',
            'Сравнение независимых прогнозов с эталонной разметкой.',
            exportBtn
        ) + `
            <div class="notice ${labeled ? '' : 'warnbox'}">
                ${labeled
                    ? 'Результаты рассчитаны на ' + labeled +
                      ' из ' + m.labeled +
                      ' размеченных фотографий. Это оценка на ' +
                      'предоставленном наборе, не доказательство ' +
                      'промышленной надёжности.'
                    : 'Метрики появятся после реального анализа. ' +
                      'Эталонная разметка не подменяет прогнозы.'
                }
            </div>

            <div class="grid four">
                ${kpi(
                    'Точность состояния',
                    pct(m.binary_accuracy),
                    m.binary_correct + ' верных / ' +
                    labeled + ' обработанных'
                )}

                ${kpi(
                    'Точность класса',
                    pct(m.accuracy),
                    m.correct + ' верных / ' +
                    labeled + ' обработанных'
                )}

                ${kpi(
                    'Recall повреждений',
                    pct(m.recall),
                    'По обработанным эталонам'
                )}

                ${kpi(
                    'Macro F1',
                    pct(m.macro_f1),
                    'По представленным классам'
                )}
            </div>

            <div class="grid four section">
                ${kpi(
                    'Охват разметки',
                    pct(m.coverage),
                    labeled + ' / ' + m.labeled
                )}

                ${kpi(
                    'Precision повреждений',
                    pct(m.precision)
                )}

                ${kpi(
                    'Точность по всему набору',
                    pct(m.end_to_end_accuracy),
                    'Необработанные не засчитаны'
                )}

                ${kpi(
                    'Среднее время',
                    m.avg_latency == null
                        ? '—'
                        : m.avg_latency + ' с',
                    'Успешные запросы с повторами'
                )}
            </div>

            <div class="card section">
                <h2>Матрица ошибок</h2>

                <p class="muted">
                    Строки — эталон, столбцы — результат ИИ.
                    Для нескольких объектов берётся наиболее
                    серьёзный прогноз по фото.
                </p>

                <div class="tablewrap">
                    <table class="matrix">
                        <thead>
                            <tr>
                                <th>Эталон / прогноз</th>

                                ${Object.keys(state.classes).map(k => `
                                    <th title="${esc(cls(k))}">
                                        ${esc(short(k))}
                                    </th>
                                `).join('')}
                            </tr>
                        </thead>

                        <tbody>
                            ${Object.entries(m.matrix).map(([k, v]) => `
                                <tr>
                                    <td>${esc(cls(k))}</td>

                                    ${Object.entries(v).map(([j, n]) => `
                                        <td class="${
                                            k === j
                                                ? 'diag'
                                                : n
                                                    ? 'nonzero'
                                                    : ''
                                        }">
                                            ${n}
                                        </td>
                                    `).join('')}
                                </tr>
                            `).join('')}
                        </tbody>
                    </table>
                </div>

                <p class="note">
                    Неопределённые прогнозы считаются неверными
                    для точности; при повреждённом эталоне —
                    пропуском для recall. Ошибки API учитываются
                    в охвате и точности по всему набору.
                </p>
            </div>

            <div class="card section">
                <h2>Расхождения с эталоном</h2>

                ${table(
                    rows.filter(r =>
                        r.prediction &&
                        r.reference_class &&
                        r.reference_class !==
                            r.prediction.primary_class
                    ),
                    true
                )}
            </div>
        `;
    }
}

function short(k) {
    return ({
        normal: 'Норма',
        coating: 'ЛКП',
        deformation: 'Деф.',
        deformation_no_coating: 'Деф. без ЛКП',
        deformation_with_coating: 'Деф. + ЛКП',
        mount: 'Крепл.',
        unknown: 'Неопр.'
    })[k];
}

function table(rs, ref) {
    if (!rs.length) {
        return `
            <div class="empty">
                Нет результатов для отображения.
            </div>
        `;
    }

    return `
        <div class="tablewrap">
            <table>
                <thead>
                    <tr>
                        <th>Фотография</th>
                        <th>Объект ИИ</th>
                        <th>Результат ИИ</th>
                        ${ref ? '<th>Эталон</th>' : ''}
                        <th>Обработка</th>
                        <th>Проверка</th>
                        <th></th>
                    </tr>
                </thead>

                <tbody>
                    ${rs.map(r => {
                        let p = r.prediction;

                        return `
                            <tr
                                data-id="${esc(r.id)}"
                                onclick="openDetail('${esc(r.id)}')"
                            >
                                <td>
                                    <div class="filecell">
                                        <img
                                            class="thumb"
                                            loading="lazy"
                                            src="/images/${r.id}.jpg"
                                        >

                                        <div>
                                            <b>${esc(r.name)}</b>
                                            <br>
                                            <small>
                                                ${esc(r.id.slice(0, 8))}
                                            </small>
                                        </div>
                                    </div>
                                </td>

                                <td>
                                    ${esc(types[p?.primary_type] || '—')}
                                </td>

                                <td>
                                    ${p
                                        ? badge(
                                            cls(p.primary_class),
                                            p.condition === 'normal'
                                                ? 'good'
                                                : p.condition === 'damaged'
                                                    ? 'bad'
                                                    : 'warn'
                                        )
                                        : '—'
                                    }
                                </td>

                                ${ref
                                    ? `<td>${esc(cls(r.reference_class))}</td>`
                                    : ''
                                }

                                <td>
                                    ${badge(
                                        states[r.state],
                                        r.state === 'done'
                                            ? 'good'
                                            : r.state === 'error'
                                                ? 'bad'
                                                : ''
                                    )}
                                </td>

                                <td>
                                    ${esc(({
                                        confirmed: 'Подтверждён',
                                        rejected: 'Отклонён',
                                        needs_review: 'На проверке'
                                    })[r.review] || '—')}
                                </td>

                                <td>›</td>
                            </tr>
                        `;
                    }).join('')}
                </tbody>
            </table>
        </div>
    `;
}

function drawTable() {
    const q = search.toLowerCase();

    let rs = rows.filter(r => [
        r.name,
        r.prediction?.objects.map(o => o.evidence).join(' '),
        cls(r.prediction?.primary_class),
        showRef ? r.reference_description : ''
    ].join(' ').toLowerCase().includes(q));

    rs = rs.filter(r =>
        filter === 'all' ||

        filter === 'mismatch' &&
            r.prediction &&
            r.reference_class &&
            r.prediction.primary_class !== r.reference_class ||

        filter === 'repair' &&
            r.prediction?.objects.some(
                o => o.defect_class === 'mount'
            ) ||

        filter === 'inspection' &&
            r.prediction?.objects.some(
                o => o.defect_class !== 'normal' &&
                     o.defect_class !== 'mount'
            ) ||

        r.state === filter ||

        r.prediction?.condition === filter
    );

    $('#registryTable').innerHTML = `
        <p class="note">
            Найдено: ${rs.length} из ${rows.length}
        </p>
    ` + table(rs, showRef || filter === 'mismatch');
}

function openDetail(id) {
    const r = rows.find(x => x.id === id);

    if (!r) return;

    selected = id;

    let p = r.prediction;

    $('#detailBody').innerHTML = `
        <div class="split">
            <div>
                <h2>${esc(r.name)}</h2>
                <small>ID ${esc(r.id)}</small>
            </div>

            <button
                class="outline"
                onclick="document.querySelector('dialog').close()"
            >
                Закрыть
            </button>
        </div>

        <div class="details section">
            <div>
                <img
                    class="photo"
                    src="/images/${r.id}.jpg"
                >

                <p class="note">
                    Фотография из набора / загрузки.
                    Географические координаты не предоставлены.
                </p>
            </div>

            <div>
                <h2>Результат ИИ</h2>

                ${badge(
                    states[r.state],
                    r.state === 'done'
                        ? 'good'
                        : r.state === 'error'
                            ? 'bad'
                            : ''
                )}

                ${p
                    ? `
                        <p>
                            Модель: ${esc(r.model)} ·
                            ${esc(r.latency)} с
                        </p>

                        ${p.objects.map(o => `
                            <div class="object">
                                <h3>
                                    ${esc(types[o.object_type])} ·
                                    ${esc(cls(o.defect_class))}
                                </h3>

                                <div class="label">
                                    Видимый признак
                                </div>

                                <p>${esc(o.evidence)}</p>

                                <small>
                                    ${esc(o.location)}
                                    ${esc(o.affected_parts.join(', '))}
                                </small>

                                <div class="notice">
                                    ${esc(o.recommendation)}
                                </div>
                            </div>
                        `).join('')}

                        <p class="note">
                            Рекомендации предварительные;
                            не являются утверждёнными
                            нормативами МГТС.
                        </p>

                        <h3>Проверка специалистом</h3>

                        <textarea
                            id="note"
                            placeholder="Комментарий"
                        >${esc(r.note)}</textarea>

                        <div class="actions">
                            <button
                                class="primary"
                                onclick="review('confirmed')"
                            >
                                Подтвердить
                            </button>

                            <button
                                class="outline"
                                onclick="review('rejected')"
                            >
                                Отклонить
                            </button>

                            <button
                                class="outline"
                                onclick="review('needs_review')"
                            >
                                На проверку
                            </button>
                        </div>
                    `
                    : `
                        <p>
                            ${esc(
                                r.error ||
                                'Фотография ещё не проанализирована.'
                            )}
                        </p>
                    `
                }

                <details class="section">
                    <summary>
                        Эталон заказчика (для проверки качества)
                    </summary>

                    <p>
                        ${esc(
                            r.reference_status ||
                            'Разметка отсутствует'
                        )}
                    </p>

                    <p>${esc(r.reference_description)}</p>
                </details>
            </div>
        </div>
    `;

    if (!$('#detail').open) {
        $('#detail').showModal();
    }
}

async function start(mode) {
    try {
        if (
            mode === 'all' &&
            !confirm(
                'Повторный прогон заменит прежние прогнозы и проверки. Продолжить?'
            )
        ) {
            return;
        }

        if (launching || state?.job.running) return;

        const parallel = Number($('#parallel')?.value || parallelChoice);

        parallelChoice = parallel;
        launching = true;

        draw();

        let r = await api('/api/process', {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json'
            },
            body: JSON.stringify({
                parallel,
                mode
            })
        });

        parallelChoice = r.parallel || parallel;

        toast('Запущено: ' + r.started);

        await refresh();

    } catch (e) {
        toast(e.message);
    } finally {
        launching = false;

        if (page === 'run') draw();
    }
}

async function upload() {
    let f = $('#files').files;

    if (!f.length) {
        return toast('Выберите файлы');
    }

    let d = new FormData();

    for (const x of f) {
        d.append('files', x);
    }

    try {
        let r = await api('/api/upload', {
            method: 'POST',
            body: d
        });

        toast(
            'Добавлено: ' + r.added +
            (r.errors.length
                ? ' · Ошибки: ' + r.errors.join(', ')
                : '')
        );

        await refresh();

    } catch (e) {
        toast(e.message);
    }
}

async function review(status) {
    try {
        await api('/api/results/' + selected + '/review', {
            method: 'PATCH',
            headers: {
                'Content-Type': 'application/json'
            },
            body: JSON.stringify({
                status,
                note: $('#note').value
            })
        });

        await refresh();

        openDetail(selected);

        toast('Результат проверки сохранён');

    } catch (e) {
        toast(e.message);
    }
}

refresh();

setInterval(async () => {
    if (state?.job.running && !polling && !launching) {
        polling = true;

        try {
            await refresh(
                page !== 'registry' && !$('#detail').open
            );

            if (page === 'registry' && $('#registryTable')) {
                drawTable();
            }
        } finally {
            polling = false;
        }
    }
}, 2200);