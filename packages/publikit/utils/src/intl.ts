/**
 * `Intl` formatters, built once per locale and options. Constructing one costs
 * far more than formatting with it, and lists and tickers format the same way
 * over and over.
 */

function cached<Options extends object, Formatter>(
  build: (locale: string | undefined, options: Options) => Formatter,
): (locale?: string, options?: Options) => Formatter {
  const formatters = new Map<string, Formatter>();
  return (locale, options = {} as Options) => {
    const key = `${locale ?? ''}|${JSON.stringify(options)}`;
    let formatter = formatters.get(key);
    if (!formatter) {
      formatter = build(locale, options);
      formatters.set(key, formatter);
    }
    return formatter;
  };
}

export const numberFormatter = cached<Intl.NumberFormatOptions, Intl.NumberFormat>(
  (locale, options) => new Intl.NumberFormat(locale, options),
);

export const relativeTimeFormatter = cached<Intl.RelativeTimeFormatOptions, Intl.RelativeTimeFormat>(
  (locale, options) => new Intl.RelativeTimeFormat(locale, options),
);
