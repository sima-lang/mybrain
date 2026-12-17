/* Подсветка ключевых слов в документе.
 *
 * Работает и в браузере (window.MBHighlight), и в Node (module.exports) —
 * чтобы логику можно было проверять тестами, а не глазами.
 *
 * Принцип: сначала находим слова в исходном тексте, потом экранируем каждый
 * кусок отдельно. Так HTML-экранирование не ломает совпадения (и наоборот).
 */
(function (root) {
  'use strict';

  var WORD_RE = /[\p{L}\p{N}_]+/gu;

  var HTML_MAP = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' };

  function escapeHtml(value) {
    return String(value == null ? '' : value).replace(/[&<>"]/g, function (c) {
      return HTML_MAP[c];
    });
  }

  function escapeRegExp(value) {
    return String(value).replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  }

  /** Слова запроса: без повторов, длинные вперёд (чтобы «видеокарта» перекрыла «видео»). */
  function keywords(query) {
    var found = String(query == null ? '' : query).match(WORD_RE) || [];
    var uniq = [];
    for (var i = 0; i < found.length; i++) {
      if (uniq.indexOf(found[i]) === -1) uniq.push(found[i]);
    }
    var long = uniq.filter(function (w) { return w.length >= 2; });
    var words = long.length ? long : uniq;
    return words.sort(function (a, b) {
      return b.length - a.length;
    });
  }

  /** Запрос без букв и цифр («&», «...»): искать как обычную подстроку. */
  function literalQuery(query) {
    var q = String(query == null ? '' : query).trim();
    if (!q || /[\p{L}\p{N}_]/u.test(q)) return '';
    return q;
  }

  /** Регулярка для подсветки: слова запроса, иначе — литерал целиком. */
  function patternFor(query) {
    var words = keywords(query);
    if (words.length) return words.map(escapeRegExp).join('|');
    var literal = literalQuery(query);
    return literal ? escapeRegExp(literal) : '';
  }

  /** HTML с <mark> вокруг совпадений. Пустой запрос — просто экранированный текст. */
  function highlight(text, query) {
    var src = String(text == null ? '' : text);
    var pattern = patternFor(query);
    if (!pattern) return escapeHtml(src);

    var re = new RegExp('(' + pattern + ')', 'giu');
    var out = '';
    var last = 0;
    var m;
    while ((m = re.exec(src)) !== null) {
      if (m[0].length === 0) {           // страховка от зацикливания
        re.lastIndex += 1;
        continue;
      }
      out += escapeHtml(src.slice(last, m.index));
      out += '<mark>' + escapeHtml(m[0]) + '</mark>';
      last = m.index + m[0].length;
    }
    out += escapeHtml(src.slice(last));
    return out;
  }

  /** Сколько раз встречается запрос (без построения HTML). */
  function countMatches(text, query) {
    var pattern = patternFor(query);
    if (!pattern) return 0;
    var re = new RegExp('(' + pattern + ')', 'giu');
    var n = 0;
    while (re.exec(String(text == null ? '' : text)) !== null) {
      n += 1;
      if (re.lastIndex === 0) re.lastIndex += 1;
    }
    return n;
  }

  var api = {
    highlight: highlight,
    keywords: keywords,
    countMatches: countMatches,
    escapeHtml: escapeHtml
  };

  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  root.MBHighlight = api;
})(typeof globalThis !== 'undefined' ? globalThis : this);
