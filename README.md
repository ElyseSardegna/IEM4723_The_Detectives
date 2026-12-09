# Where to Stay in Boston - IEM 4723 - The Detectives

A Streamlit dashboard that helps a visitor choose where to stay in Boston. It combines tourist attractions with
crime data on a map, shows crime statistics, and uses a Gurobi optimizer to recommend accommodation locations.

The system is made of Docker containers (MySQL, Redis, phpMyAdmin, JupyterLab, and the Streamlit dashboard).
All data is committed in the [Data](Data) folder, so nothing needs to be downloaded or placed by hand.

## Requirements

- Docker Desktop
- Git
- Free ports on your machine: `1111`, `2222`, `3333`, `4444`, `5555`
- Internet access on the first run (to pull images and Python packages)
- A Gurobi license is recommended. Without one uploaded to the Code file as gurobi.lic, everything works except the optimizer on the second dashboard tab. More information is below.

## How to run the container

```bash
git clone https://github.com/ElyseSardegna/IEM4723_The_Detectives.git
cd IEM4723_The_Detectives/Code
docker compose up -d --build
```

Check that the data upload succeeded using docker compose logs loader. Then open the dashboard at **http://localhost:5555**

The dashboard may show an error for the first few seconds if you open it before the loader has finished; refresh once the loader has exited.

## URLs and credentials

| Service | URL / address | Login |

| Dashboard (Streamlit) | http://localhost:5555 | none |
| phpMyAdmin | http://localhost:2222 | logs in automatically (user `root`) |
| JupyterLab | http://localhost:4444 | token `OSUGoPokes` |
| MySQL | `localhost:1111` | user `root`, password `OSUGoPokes`, database `IEM4723_The_Detectives` |
| Redis (external clients) | `localhost:3333` | none |

These credentials are local, development values hardcoded in [Code/docker-compose.yml](Code/docker-compose.yml)
and [Code/db.py](Code/db.py). If you're worried about security, you'll want to develop another method to protect your data or remove the code that automatically submits the correct password and force that step back to the user.

## Gurobi license

The optimizer uses Gurobi ([Code/optimizer.py](Code/optimizer.py)). A license file is **not** committed (it is listed in
[Code/.gitignore](Code/.gitignore)). The `Code` folder is mounted into the containers, so a file named `Code/gurobi.lic` is picked up automatically.

- **Without a license**: the databases, data upload, attraction map, crime map and crime statistics all work. On the
  "Map of Recommended Locations" tab, the optimizer button is replaced by a message saying no Gurobi license was found. The same message will be displayed if your license is incorrectly uploaded or is invalid.
- **To enable the optimizer**: upload your own Gurobi license in `Code/gurobi.lic`, then run `docker compose restart streamlit`. Free academic licenses are available at
  https://www.gurobi.com/academia/academic-program-and-licenses/

## Using the dashboard

The dashboard has three tabs:
- **Attractions** — Boston map showing the attractions, optionally the crimes, and the recommended locations.
- **Optimizer** — choose attractions, the date range for crimes, and the optimizer weights, then run the optimizer.
- **Statistics** — crime statistics, including searchable tables

## Project layout

```
Data/                         CSV data (committed): attractions and one year of Boston crime data
Code/
  docker-compose.yml          Defines all services
  Dockerfile                  Image shared by jupyter, loader and streamlit
  requirements.txt            Python dependencies
  mySQL.py                    Uploads the CSVs in Data/ to MySQL (run by the loader service)
  db.py                       MySQL / Redis connections and read_table()
  convert_coordinates.py      Converts coordinates for the crime records with missing lat/lon
  optimizer.py                Gurobi optimization model
  run_optimizer.py            Runs the optimizer
  dashboard.py                Streamlit dashboard
  *.ipynb                     Example/exploration notebooks (open through JupyterLab)
```

