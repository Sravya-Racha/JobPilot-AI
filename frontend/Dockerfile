FROM node:22-alpine
WORKDIR /app
RUN chown node:node /app
COPY --chown=node:node package*.json ./
USER node
RUN npm ci
COPY --chown=node:node . .
EXPOSE 3000
ENV NODE_ENV=production
RUN npm run build
CMD ["npm", "run", "start"]
