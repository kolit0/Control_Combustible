import type { Config } from "tailwindcss";

const config: Config = {
  content: [
    "./src/pages/**/*.{js,ts,jsx,tsx,mdx}",
    "./src/components/**/*.{js,ts,jsx,tsx,mdx}",
    "./src/app/**/*.{js,ts,jsx,tsx,mdx}",
  ],
  theme: {
    extend: {
      colors: {
        vencatalyst: {
          red: "#E31B23",
          darkRed: "#B81219",
          lightRed: "#FEF2F2",
          navy: "#0F172A",
          slate: "#334155",
          bg: "#F4F6F9",
        },
      },
    },
  },
  plugins: [],
};

export default config;
