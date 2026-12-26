import MarkdownIt from "markdown-it";

const md = new MarkdownIt({ html: false, linkify: false, maxNesting: 32 });
// Never give the browser a local href. Project links are resolved against
// the originating file and opened via the same host's confined file API.
md.disable("image");
const external = /^https?:\/\//i;
md.validateLink = (url: string) =>
  external.test(url) || !/^(?:[a-z][\w+.-]*:|[/\\#])/i.test(url);
md.renderer.rules.link_open = (tokens, i, options, _env, self) => {
  const token = tokens[i];
  const href = String(token.attrGet("href") ?? "");
  if (external.test(href)) {
    token.attrSet("rel", "noopener noreferrer");
    token.attrSet("target", "_blank");
  } else {
    token.attrSet("data-project", href);
    token.attrSet("href", "#");
  }
  return self.renderToken(tokens, i, options);
};

function projectPath(path: string, href: string): string | undefined {
  if (!path.startsWith("/")) return;
  let relative: string;
  try {
    relative = decodeURIComponent(href.split(/[?#]/)[0]);
  } catch {
    return;
  }
  if (!relative || relative.startsWith("/") || relative.includes("\\") || relative.includes("\0"))
    return;
  const parts = path.split("/").slice(1, -1);
  for (const part of relative.split("/")) {
    if (part === "..") {
      if (!parts.length) return;
      parts.pop();
    } else if (part && part !== ".") parts.push(part);
  }
  if (parts.length) return "/" + parts.join("/");
}

export function render(
  target: HTMLElement,
  source: string,
  path: string,
  open: (path: string) => void,
) {
  target.innerHTML = md.render(source);
  target.onclick = (event) => {
    if (!(event.target instanceof Element)) return;
    const link = event.target.closest<HTMLAnchorElement>("a[data-project]");
    if (!link) return;
    event.preventDefault();
    const destination = projectPath(path, link.dataset.project ?? "");
    if (destination) open(destination);
  };
}
