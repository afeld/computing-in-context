// Hides HTML comments, which MyST otherwise prints as text. Remove once Jupyter Book includes the fix (mystmd 1.15.0): https://github.com/jupyter-book/mystmd/pull/3163

const transform = {
  name: "html-comments",
  stage: "document",
  plugin:
    (_, { selectAll }) =>
    (tree) => {
      for (const node of selectAll("html", tree)) {
        if (/^<!--(?:(?!-->)[\s\S])*-->$/.test(node.value.trim()))
          node.type = "comment";
      }
    },
};

export default { name: "HTML comments", transforms: [transform] };
