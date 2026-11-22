// Pure-JavaScript build (webpack + Babel): no native binaries, so it also works on
// locked-down Windows machines where Application Control blocks compiled files.
const path = require("path");
const HtmlWebpackPlugin = require("html-webpack-plugin");

module.exports = (env, argv) => ({
  entry: "./src/main.jsx",
  output: {
    path: path.resolve(__dirname, "dist"),
    filename: "[name].[contenthash].js",
    publicPath: "/",
    clean: true,
  },
  resolve: { extensions: [".jsx", ".js"] },
  module: {
    rules: [
      {
        test: /\.jsx?$/,
        exclude: /node_modules/,
        use: {
          loader: "babel-loader",
          options: { presets: ["@babel/preset-env", ["@babel/preset-react", { runtime: "automatic" }]] },
        },
      },
      { test: /\.css$/, use: ["style-loader", "css-loader"] },
    ],
  },
  plugins: [new HtmlWebpackPlugin({ template: "./public/index.html" })],
  devtool: argv.mode === "production" ? false : "eval-source-map",
  devServer: {
    port: 5173,
    hot: true,
    compress: false, // gzip would buffer the streamed (SSE) answers
    historyApiFallback: true,
    // Requests to /api/* are forwarded to FastAPI, so the browser sees one origin (no CORS issues).
    proxy: [
      {
        context: ["/api"],
        target: "http://localhost:8000",
        pathRewrite: { "^/api": "" },
        changeOrigin: true,
      },
    ],
  },
});
