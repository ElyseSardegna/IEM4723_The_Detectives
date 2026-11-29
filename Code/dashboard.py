# Navigate to the /Code file using cd
# Run docker compose up -d --build streamlit
#    Now you can access the dashboard at localhost:5555
# run docker compose exec streamlit python Upload_Data_to_SQL.py 
#    This will upload the data to MySQL and print a report of what was uploaded
#    You can also verify upload from localhost:2222

import csv 
import pandas as pd
import streamlit as st

st.title("Where to stay in Boston")
st.caption("Based on proximity to attractions and distance from crime-ridden areas")

attractions = []
crime_type = ["Violent", "Nonviolent"]
# Idea is to pull data from sql into redis or basic python objects?

st.sidebar.header("Filters")
user_attractions = st.sidebar.multiselect("Attractions", attractions, default=attractions)
user_crime_type = st.sidebar.multiselect("Crimes To Avoid", crime_type, default=crime_type)



#Testing st.map using code from docs.streamlit.io/develop/api-reference/charts/st.map
df2 = pd.DataFrame( {"Name": ["Freedom Trail", "Quincy Market", "Boston Public Market", "North End District", "Museum of Fine Arts"],
                     "lat": [42.36308198, 42.36040287, 42.36181457, 42.36399527, 42.33952013],
                     "lon": [-71.05617007, -71.0547788, -71.05758042, -71.05449342, -71.09406258]})
df3 = pd.DataFrame( {"lat" : [42.349056, 42.30971857, 42.26255558, 42.33827684, 42.26361598],
                     "lon" : [-71.1504985, -71.10429432, -71.10186986, -71.08225392, -71.10395203]
                    })

st.caption("\n\nst.map — 5 Boston Attractions")
df3["color"] = "#00DBA2"
df2["color"] = "#FF6B6B"

combined_df = pd.concat([df2, df3], ignore_index=True)
st.map(combined_df, latitude="lat", longitude="lon", color="color")



