# Build context is the repo root
# so paths are from IEM4723_The_Detectives/
FROM quay.io/jupyter/datascience-notebook:latest

USER root

# plan to mount license at runtime
ENV GRB_LICENSE_FILE=/opt/gurobi/gurobi.lic

# create license directory
RUN mkdir -p /opt/gurobi && chown ${NB_UID}:${NB_GID} /opt/gurobi

# Install every Python package the project needs (listed in Code/requirements.txt)
COPY Code/requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt && rm /tmp/requirements.txt

# Copy the CSV data into image so it's available w/out volume mounting
# mySQL.py reads from this 
COPY --chown=jovyan:users Data /home/jovyan/data

USER ${NB_UID}

# Set the default working directory
WORKDIR /home/jovyan/iem4723

# Jupyter listens on 8888 in container & maps to 4444 on localhost in compose file
EXPOSE 8888
EXPOSE 8501
CMD ["start-notebook.sh"]
