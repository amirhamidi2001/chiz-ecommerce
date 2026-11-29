// The API's base URL (".../api"). One definition, shared by the axios instance
// (services/api.js) and anything that has to print an API address into the page,
// such as the blog's RSS <link rel="alternate"> (the feed is served by Django).
export const API_BASE_URL = import.meta.env.VITE_API_BASE_URL || 'http://localhost:8000/api';
