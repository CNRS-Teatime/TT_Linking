import os

from dotenv import load_dotenv

from linking import link_all_notices
from transferToNeo4j import transfer_links_to_neo4j

if __name__ == "__main__":
    load_dotenv()

    link_all_notices()

    if "NEO4J" in os.environ:
        transfer_links_to_neo4j()
    else :
        print("No transfer to a neo4j database")