# The browser of one test run, and the relay beside it. Build context: infra/.
# The version matches the playwright package in pyproject.toml.
FROM mcr.microsoft.com/playwright:v1.66.1-noble
# Installed now: at run time there is no internet to fetch it from.
RUN mkdir /opt/rootproof && cd /opt/rootproof \
    && npm install --no-audit --no-fund playwright@1.66.1
COPY browser-supervise.js /opt/rootproof/supervise.js
USER pwuser
ENTRYPOINT ["node", "/opt/rootproof/supervise.js"]
