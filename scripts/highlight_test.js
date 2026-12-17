#!/usr/bin/env node
/* Тесты подсветки ключевых слов (ui/highlight.js).
 *
 * Запуск: node scripts/highlight_test.js
 * Ключевое, что проверяем: экранирование HTML не ломает совпадения,
 * спецсимволы регулярки не ломают поиск, регистр и кириллица работают.
 */
'use strict';

const path = require('path');
const api = require(path.join(__dirname, '..', 'ui', 'highlight.js'));

let failed = 0;

function check(name, actual, expected) {
  const ok = actual === expected;
  if (!ok) failed += 1;
  console.log(`  ${ok ? 'ОК' : 'ПРОВАЛ'}: ${name}`);
  if (!ok) {
    console.log(`     получено: ${JSON.stringify(actual)}`);
    console.log(`     ожидалось: ${JSON.stringify(expected)}`);
  }
}

console.log('=== подсветка ключевых слов ===');

check('простое совпадение',
  api.highlight('закон Ома и сопротивление', 'Ома'),
  'закон <mark>Ома</mark> и сопротивление');

check('регистр не важен',
  api.highlight('Видеокарта и видеокарты', 'видеокарт'),
  '<mark>Видеокарт</mark>а и <mark>видеокарт</mark>ы');

check('несколько слов',
  api.highlight('сила тока равна напряжению', 'сила напряжению'),
  '<mark>сила</mark> тока равна <mark>напряжению</mark>');

check('длинное слово не режется коротким',
  api.highlight('видеокарта', 'видео видеокарта'),
  '<mark>видеокарта</mark>');

check('HTML экранируется, а не исполняется',
  api.highlight('<b>опасно</b>', 'опасно'),
  '&lt;b&gt;<mark>опасно</mark>&lt;/b&gt;');

check('запрос из одних знаков ищется как подстрока',
  api.highlight('a & b', '&'),
  'a <mark>&amp;</mark> b');

// Подсвечиваются именно СЛОВА запроса — так же, как их индексирует поиск.
// Знаки препинания внутри скобок в подсветку не входят.
check('спецсимволы регулярки внутри запроса не ломают поиск',
  api.highlight('цена 100 (руб.) [скидка]', '(руб.) [скидка]'),
  'цена 100 (<mark>руб</mark>.) [<mark>скидка</mark>]');

check('кириллица целиком',
  api.highlight('Пример: извещение', 'пример'),
  '<mark>Пример</mark>: извещение');

check('пустой запрос — только экранирование',
  api.highlight('<текст>', ''),
  '&lt;текст&gt;');

check('нет совпадений — текст без изменений',
  api.highlight('обычный текст', 'нетут'),
  'обычный текст');

check('подсветка всех вхождений',
  api.highlight('кот кот кот', 'кот'),
  '<mark>кот</mark> <mark>кот</mark> <mark>кот</mark>');

check('счётчик совпадений',
  api.countMatches('кот кот кот', 'кот'), 3);

check('счётчик: ноль при пустом запросе',
  api.countMatches('кот', ''), 0);

check('ключевые слова без повторов, длинные вперёд',
  api.keywords('видео видео видеокарта').join(','), 'видеокарта,видео');

check('однобуквенный запрос тоже подсвечивается',
  api.highlight('а и б', 'а'),
  '<mark>а</mark> и б');

console.log(failed ? `\nЕСТЬ ПРОВАЛЫ: ${failed}` : '\nВСЁ ХОРОШО: подсветка работает.');
process.exit(failed ? 1 : 0);
