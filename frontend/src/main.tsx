import React from 'react';
import ReactDOM from 'react-dom/client';
import App from './App';
import Clock from './Clock';
import './styles.css';

const Root = window.location.pathname === '/clock' || window.location.pathname === '/clock/' ? Clock : App;

ReactDOM.createRoot(document.getElementById('root')!).render(
  <React.StrictMode><Root /></React.StrictMode>,
);
