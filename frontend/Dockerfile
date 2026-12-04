FROM node:22-alpine

WORKDIR /app

COPY --chown=node:node package*.json ./
USER node
RUN npm install --no-audit --no-fund

COPY --chown=node:node . .

EXPOSE 5173
CMD ["npm", "run", "dev", "--", "--host", "0.0.0.0"]
