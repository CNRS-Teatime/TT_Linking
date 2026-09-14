from os import getenv
from arango import ArangoClient, database
from dotenv import load_dotenv

import spacy
from spacy.tokens import Doc
from sklearn.metrics.pairwise import cosine_similarity

spacy.prefer_gpu()

def ragged_mean(tensor):
    # Sum all values in the Ragged tensor
    total = tensor.data.sum(axis=0)
    # Count the number of elements (non-padding)
    count = (tensor.lengths > 0).sum()
    # Compute the mean
    return total / count

def hybrid_similarity(doc, concept, exact_weight=0.5, semantic_weight=0.5):
    """
    Hybrid metric of similarity between a document and a thesaurus term
    :param doc:
    :param concept:
    :param exact_weight:
    :param semantic_weight:
    :return:
    """
    # Exact matching TODO : Find inclusion, not intersection
    tokens1 = {token.lemma_.lower() for token in doc}
    tokens2 = {token.lemma_.lower() for token in concept}
    exact_matches = len(tokens1.intersection(tokens2))
    exact_score = exact_matches / min(len(tokens1), len(tokens2)) if tokens1 or tokens2 else 0.0

    # Semantic similarity using transformer embeddings
    print(dir(doc._.trf_data))
    doc_embeddings = doc._.trf_data.last_hidden_layer_state
    concept_embeddings = concept._.trf_data.last_hidden_layer_state

    # Compute the mean of the Ragged tensors
    doc_mean = ragged_mean(doc_embeddings).reshape(1, -1)
    concept_mean = ragged_mean(concept_embeddings).reshape(1, -1)

    # Compute cosine similarity
    semantic_score = cosine_similarity(doc_mean, concept_mean)[0][0]

    # Hybrid score
    return (exact_weight * exact_score) + (semantic_weight * semantic_score)

def link_document_coll_with_thesaurus(db: database.StandardDatabase, thesaurus_name : str, document_collection_name : str, nlp : spacy.Language):
    """
    From a thesaurus name and collection name, search all links through word tokenization between a document and the concept names of a thesaurus.
    :param db: ArangoDB database API wrapper
    :param thesaurus_name:
    :param document_collection_name:
    :param nlp: Spacy language model instance.
    :return:
    """
    edge_collection_name = f"{document_collection_name}_linking"

    if not db.has_collection(thesaurus_name):
        print(f"The {thesaurus_name} collection is not in the database")

    if not db.has_collection(document_collection_name):
        print(f"The {document_collection_name} collection is not in the database")

    thesaurus_coll = db.collection(thesaurus_name)
    document_collection : database.StandardCollection = db.collection(document_collection_name)

    if db.has_collection(edge_collection_name):
        edge_collection: database.StandardCollection = db.collection(edge_collection_name)
    else:
        edge_collection: database.StandardCollection = db.create_collection(edge_collection_name, edge=True)

    name_to_id_thesaurus_map = {}
    for term in thesaurus_coll.all():
        # Check if the term is not empty, too short to be meainingful or only numbers
        if term['name'] is not None and term['name'] != "" and len(term['name']) > 2 and not term['name'].replace('.', '').isdigit():
            name_to_id_thesaurus_map[term['name']] = term['_id']

    thesaurus_terms_patterns : list[Doc] = cleanup_term_list([nlp(term) for term in name_to_id_thesaurus_map.keys()])

    documents = list(document_collection.all())

    for document in documents:
        for question in document:
            if question in ["HOW", "WHERE", "WHEN", "WHO", "WHY", "WHICH", "WHAT"]:
                for source in document[question]:
                    if document[question][source]["value"] is not None and document[question][source]["value"].replace(" ", "") != "":
                        text = nlp(document[question][source]["value"])
                        if len(text) > 0:
                            for term in thesaurus_terms_patterns:
                                if hybrid_similarity(text, term, exact_weight=0.7, semantic_weight=0.3) > 0.8:
                                    edge_collection.insert(
                                        {"_from": document["_id"], "_to": name_to_id_thesaurus_map[term.text],
                                         "question": question,
                                         "source": source}
                                    )

def cleanup_term_list(nlp_doc_list : list[Doc]) -> list[Doc]:
    """
    Removes unwanted terms from a list of thesaurus concepts.
    Namely : Single digits, Concepts containing only an Auxilliary term or determinant.
    :param nlp_doc_list: A list containing tokenized spacy documents
    :return: The same list but cleaned up
    """

    for doc in nlp_doc_list :
        if len(doc) == 0: # Document is empty
            nlp_doc_list.remove(doc)
        elif len(doc) == 1: # Document contains a single token
            # We check if the token is irrelevant when alone : tags from https://universaldependencies.org/u/pos/
            if doc[0].pos_ in ["AUX", "DET", "PRON", "SYM", "CCONJ", "ADP", "PUNCT", "NUM"]:
                print(doc)
                nlp_doc_list.remove(doc)

    return nlp_doc_list


def link_all_notices() -> None:
    """
    Manages linking all notice collections defined in the .env, to all the available thesaurus in the database.
    Results are stored in the associated linking collection in the database itself.
    """

    load_dotenv()
    client: ArangoClient = ArangoClient(hosts=getenv("DB_ADDRESS"))
    db: database.StandardDatabase = client.db(getenv("DB_NAME"), username=getenv("DB_USER"),
                                              password=getenv("DB_PASSWORD"))

    notice_collections = getenv("DOC_COLLECTIONS").split(",")

    for coll in notice_collections:
        edge_coll = f"{coll}_linking"
        if db.has_collection(edge_coll):
            db.collection(edge_coll).truncate()

    thesaurus_collections = []

    for collection in db.collections():
        if collection["name"].find("th") == 0 and collection["name"].find("_relations") == -1:  # It is a thesaurus
            thesaurus_collections.append(collection["name"])

    french_nlp = spacy.load("fr_dep_news_trf")

    # Register the `trf_data` extension
    if not Doc.has_extension("trf_data"):
        Doc.set_extension("trf_data", default=None)

    for document_collection in notice_collections:
        for theso_collection in thesaurus_collections:
            print(theso_collection)
            link_document_coll_with_thesaurus(db, theso_collection, document_collection, french_nlp)