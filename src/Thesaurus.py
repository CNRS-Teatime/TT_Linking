from arango.database import StandardDatabase
from spacy.tokens import Doc


class Thesaurus: #Root node of a tree
    def __init__(self, start_document : dict[str, str], theso_documents : list[dict[str, str]], edges : list[dict[str, str]], parent = None):
        """
        Creates a new Thesaurus instance from its document collection and edges.
        :param start_document: The document of this node, the constructor will propagate the tree starting from here
        :param theso_documents:
        :param edges:
        """
        self.data : dict[str, str] = start_document
        self.childrens : list[Thesaurus] | None = None
        self.parent : Thesaurus | None = parent
        self.tokenized : Doc | None = None
        self.embedding = None

        children_candidates : list[str] = [] #Ids of possible childrens , will be checked against theso_documents
        for edge in edges:
            if edge["_from"] == self.data["_id"] and edge["type"] == "narrower": # Outgoing edge from the current node
                children_candidates.append(edge["_to"])

        if len(children_candidates) > 0:
            self.childrens = []
            for concept in theso_documents:
                if concept["_id"] in children_candidates:
                    self.childrens.append(Thesaurus(concept, theso_documents, edges, parent = self))

    def get_childrens(self) -> list | None:
        """
        Get the current nodes childrens
        :return: a list of Thesaurus objects or None
        """
        return self.childrens

    def get_parent(self):
        """
        Get the parent of current node
        :return: A Thesaurus object or None if the node is the root
        """
        return self.parent

def build_thesaurus_from_name(db : StandardDatabase, theso_name : str) -> Thesaurus | None:
    """
    From an arangoDB database API wrapper and a name, creates a thesaurus object or return None if it does not contain a root
    :param db:
    :param theso_name:
    :return:
    """
    thesaurus_coll = list(db.collection(theso_name))
    edge_coll = list(db.collection(f"{theso_name}_relations"))

    for doc in thesaurus_coll:
        if doc['type'] == "Scheme":
            start_node = doc
            return Thesaurus(start_node, thesaurus_coll, edge_coll)

    return None