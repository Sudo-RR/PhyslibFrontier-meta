# Arena design and CSS

The Arena shares physlib.io's typography, colours and footer: Geist for text, STIX Two Text for page titles and section headings (`--serif`), the paper page and ink text, white cards with `--radius-lg` corners, and the dark footer sheet. Keep it plain: one page with a few views, switched by the address's `#fragment`.

| File | Holds |
| --- | --- |
| [`public/physlib-theme.css`](public/physlib-theme.css) | Physlib's fonts, light and dark colour tokens, base forms and buttons. Use `--foreground` and `--muted` for text, `--accent` for interaction, and `--background`, `--surface`, `--surface-secondary` and `--border` for surfaces. |
| [`public/styles.css`](public/styles.css) | Imports the theme. The banner, header, and the styles of the Arena's views. |
| [`public/index.html`](public/index.html) | The header, one `<section data-view="…">` per view, and Physlib's footer. |
| [`public/app.js`](public/app.js) | Loads each view's data and shows it. |
| [`public/physlib-navbar.js`](public/physlib-navbar.js) | The light/dark switch in the header. |
| [`public/landing-ripple.js`](public/landing-ripple.js) | The landing page's grid: straight at rest, it ripples and shows 0s and 1s under the pointer. Still for touch and reduced motion. |

Use `button primary` for the main action, `button` for others, and `text-button` for links that act like buttons.

## Add a view

1. Add a `<section data-view="name" hidden>` to `index.html`, with one `h1 class="view-title"`.
2. Add a header link `<a class="site-nav-type" href="#name">`.
3. Add a function to `VIEWS` in `app.js` that loads and shows its data.

## Safety

Text people submitted is only ever set with `textContent`, never as HTML. The server's Content Security Policy only allows scripts from the Arena itself, so keep all scripts in files: no inline `<script>` and no `onclick=` attributes.

## Before merging a change to the pages

Check it in light and dark mode, at phone and desktop widths, and with the keyboard alone.
