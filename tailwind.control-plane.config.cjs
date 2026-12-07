module.exports = {
  content: [
    "./control_plane/templates/**/*.html",
    "./control_plane/forms.py",
    "./control_plane/views.py",
    "./static/js/control-plane-app.js",
    "./templates/home.html",
  ],
  theme: {
    extend: {
      boxShadow: { soft: "0 18px 60px -22px rgba(15, 23, 42, 0.4)" },
    },
  },
};
