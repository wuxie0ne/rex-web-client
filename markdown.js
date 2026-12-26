import MarkdownIt from "markdown-it";

const md = new MarkdownIt({ html: false, linkify: false, maxNesting: 32 });
// Never give the browser a local href. Project links are resolved against
// the originating file and opened via the same host's confined file API.
md.disable("image");
const external = /^https?:\/\//i;
md.validateLink = (url) =>
  external.test(url) || !/^(?:[a-z][\w+.-]*:|[/\\#])/i.test(url);
md.renderer.rules.link_open = (tokens, i, options, env, self) => {
  const token = tokens[i],
    href = token.attrGet("href");
  if (external.test(href)) {
    token.attrSet("rel", "noopener noreferrer");
    token.attrSet("target", "_blank");
  } else {
    token.attrSet("data-project", href);
    token.attrSet("href", "#");
  }
  return self.renderToken(tokens, i, options);
};
export function render(target, source, path, open) {
  target.innerHTML = md.render(source);
  target.onclick = (e) => {
    const link = e.target.closest("a[data-project]");
    if (!link) return;
    e.preventDefault();
    if (!path.startsWith("/")) return;
    const parts = path.split("/").slice(1, -1);
    let relative;
    try {
      relative = decodeURIComponent(link.dataset.project.split(/[?#]/)[0]);
    } catch {
      return;
    }
    if (!relative || relative.startsWith("/") || relative.includes("\\"))
      return;
    for (const part of relative.split("/")) {
      if (part === "..") {
        if (!parts.length) return;
        parts.pop();
      } else if (part && part !== ".") parts.push(part);
    }
    if (parts.length) open("/" + parts.join("/"));
  };
}
