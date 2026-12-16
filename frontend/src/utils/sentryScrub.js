// src/utils/sentryScrub.js
// Removes personal data and secrets from everything the browser sends to Sentry.
// dataCollection (main.jsx) switches the SDK's own collection off; this is the
// last line for what still ends up in messages, URLs and breadcrumbs.
// It matches patterns only: never put a customer's name or address in an Error message.

const FILTERED = '[Filtered]';

// Character classes written as escapes (Western, Persian U+06F0-9, Arabic-Indic U+0660-9):
// numerals.js is the only file allowed to spell Persian digits out.
const ZERO = '0\\u06F0\\u0660';
const EIGHT = '8\\u06F8\\u0668';
const NINE = '9\\u06F9\\u0669';
const DIGIT = '0-9\\u06F0-\\u06F9\\u0660-\\u0669';
const PHONE = new RegExp(
  `(?<![A-Za-z0-9])(?:\\+[${NINE}][${EIGHT}]|[${ZERO}]{2}[${NINE}][${EIGHT}]|[${NINE}][${EIGHT}]|[${ZERO}])` +
    `[${NINE}][${DIGIT}]{9}(?![${DIGIT}])`,
  'g',
);

const PATTERNS = [
  [PHONE, () => FILTERED],
  [/[\w.+-]+@[\w-]+(?:\.[\w-]+)+/g, () => FILTERED],
  // /reset-password/<uid>/<token>
  [/(\/reset-password\/)[^\s"'?#]+/g, (_, prefix) => prefix + FILTERED],
  // Query strings (tokens, search terms, payment authority).
  [/\?[^\s"'#]*/g, () => '?' + FILTERED],
];

export function scrubText(text) {
  return PATTERNS.reduce((out, [pattern, replacement]) => out.replace(pattern, replacement), text);
}

function scrubValue(value) {
  if (typeof value === 'string') return scrubText(value);
  if (Array.isArray(value)) return value.map(scrubValue);
  if (value && typeof value === 'object') {
    return Object.fromEntries(Object.entries(value).map(([k, v]) => [k, scrubValue(v)]));
  }
  return value;
}

// beforeSend. Keeps the spec's cookie removal and also drops everything else
// that can identify a person.
export function scrubEvent(event) {
  if (event.request) {
    delete event.request.cookies;
    delete event.request.data;
    delete event.request.query_string;
  }
  delete event.user;
  return scrubValue(event);
}

export function scrubBreadcrumb(breadcrumb) {
  return scrubValue(breadcrumb);
}
