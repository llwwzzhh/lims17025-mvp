FROM node:22-alpine

WORKDIR /app

COPY --chown=node:node package*.json ./
# WORKDIR is created by the base image as root; grant the unprivileged
# runtime user ownership before npm creates node_modules.
RUN chown node:node /app
USER node
RUN npm install --no-audit --no-fund

COPY --chown=node:node . .

EXPOSE 5173
CMD ["npm", "run", "dev", "--", "--host", "0.0.0.0"]
