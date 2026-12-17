import datetime
from os import getenv
from arango import ArangoClient, database
from dotenv import load_dotenv
import spacy
import numpy as np
from sentence_transformers import SentenceTransformer
from sklearn.metrics.pairwise import cosine_similarity
from spacy.tokens import Doc

# Load spaCy for tokenization (exact matching)
spacy.prefer_gpu()
nlp: spacy.Language = spacy.load("fr_core_news_sm")  # Lightweight model for tokenization only

# Load SentenceTransformer for semantic similarity
sentence_model = SentenceTransformer('dangvantuan/sentence-camembert-large')  # French fine-tuned model
MAX_LENGTH = 256  #maximum number of tokens for this model
EXACT_WEIGHT = 0.2


def hybrid_similarity(doc, concept, doc_embedding, concept_embedding, exact_weight=0.5, semantic_weight=0.5):
    """
    Hybrid metric of similarity between a document and a thesaurus term.
    Uses spaCy for exact matching and SentenceTransformer for semantic similarity.
    """
    # Exact matching (using spaCy)
    tokens1 = {token.lemma_.lower() for token in doc}
    tokens2 = {token.lemma_.lower() for token in concept}
    exact_matches = len(tokens1.intersection(tokens2))
    exact_score = exact_matches / min(len(tokens1), len(tokens2)) if tokens1 or tokens2 else 0.0

    # Semantic similarity (using SentenceTransformer)
    semantic_score = cosine_similarity([doc_embedding], [concept_embedding])[0][0]

    # Hybrid score
    return (exact_weight * exact_score) + (semantic_weight * semantic_score)

def link_kg_node_with_thesaurus(db: database.StandardDatabase, thesaurus: str,
                                      document_collection_name: str):

    edge_collection_name = f"{document_collection_name}_linking"

    if not db.has_collection(document_collection_name):
        print(f"The {document_collection_name} collection is not in the database")
        return

    if not db.has_collection(thesaurus):
        print(f"The {thesaurus} collection is not in the database")
        return

    document_collection = db.collection(document_collection_name)
    thesaurus_coll = db.collection(thesaurus)

    if db.has_collection(edge_collection_name):
        edge_collection: database.StandardCollection = db.collection(edge_collection_name)
    else:
        edge_collection: database.StandardCollection = db.create_collection(edge_collection_name, edge=True)

    concepts = list(thesaurus_coll.all())

    # Concepts will be parsed repeatedly so we store their tokenized and vectorized representation in advance
    # to prevent a great deal of unnecessary computations
    print("Tokenizing and encoding concepts")

    nlp_concepts: list[Doc] = list(nlp.pipe([concept["name"] for concept in concepts]))
    concepts, nlp_concepts = cleanup_term_list(concepts, nlp_concepts)  # Removing unwanted concepts and tokens

    trf_concepts: list[np.ndarray[tuple, np.dtype]] = [sentence_model.encode(concept.text, convert_to_tensor=False) for
                                                       concept in nlp_concepts]
    print("Done")
    # Create edges based on hybrid similarity
    documents = list(document_collection.all())
    date = str(datetime.datetime.now())

    for doc in documents:
        # Ignoring small or empty fields or numerical values
        text = nlp(doc["value"])
        chunks = []
        if len(text) > MAX_LENGTH:  # We have to many tokens
            for i in range(0, len(text), MAX_LENGTH):
                chunks.append(text[i: i + MAX_LENGTH])
        else:
            chunks.append(text)
        if len(text) > 0:
            for chunk in chunks:
                doc_embedding = sentence_model.encode(chunk.text, convert_to_tensor=False)
                for j, concept in enumerate(nlp_concepts):
                    score = hybrid_similarity(chunk, concept, doc_embedding, trf_concepts[j],
                                              exact_weight=EXACT_WEIGHT,
                                              semantic_weight=1 - EXACT_WEIGHT)
                    if score > 0.6:  # Arbitrary hreshold for creating a link
                        # Edges contain provenance information for safekeeping
                        edge = {
                            "_from": doc['_id'],
                            "_to": concepts[j]['_id'],
                            "score": str(score),
                            "type": "hybrid_similarity",
                            "date_of_linking": date,
                            "exact_weight": str(EXACT_WEIGHT),
                            "semantic_weight": str(1 - EXACT_WEIGHT)
                        }
                        print(f"{text.text} <=> {concept.text} = {score}")
                        print(concepts[j]["name"])
                        edge_collection.insert(edge)

def link_document_coll_with_thesaurus(db: database.StandardDatabase, thesaurus: str,
                                      document_collection_name: str):
    """
    Links documents to thesaurus terms using hybrid similarity.
    """
    edge_collection_name = f"{document_collection_name}_linking"

    if not db.has_collection(document_collection_name):
        print(f"The {document_collection_name} collection is not in the database")
        return

    if not db.has_collection(thesaurus):
        print(f"The {thesaurus} collection is not in the database")
        return

    document_collection = db.collection(document_collection_name)
    thesaurus_coll = db.collection(thesaurus)

    if db.has_collection(edge_collection_name):
        edge_collection: database.StandardCollection = db.collection(edge_collection_name)
    else:
        edge_collection: database.StandardCollection = db.create_collection(edge_collection_name, edge=True)

    concepts = list(thesaurus_coll.all())

    #Concepts will be parsed repeatedly so we store their tokenized and vectorized representation in advance
    # to prevent a great deal of unnecessary computations
    print("Tokenizing and encoding concepts")

    nlp_concepts: list[Doc] = list(nlp.pipe([concept["name"] for concept in concepts]))
    concepts, nlp_concepts = cleanup_term_list(concepts, nlp_concepts) # Removing unwanted concepts and tokens

    trf_concepts: list[np.ndarray[tuple, np.dtype]] = [sentence_model.encode(concept.text, convert_to_tensor=False) for concept in nlp_concepts]
    print("Done")
    # Create edges based on hybrid similarity
    documents = list(document_collection.all())
    for document in documents:
        for question in document["CH_Process_Event"]: # Each document is a JSON file with questions as the highest order field
            if question in ["HOW"]:
                for element in document["CH_Process_Event"][question]:
                    for source in element:
                        if source == "technique":
                            if element[source] is not None and element[source].replace(" ", "") != "" and len(element[source]) > 2 or element[source].replace('.', '').isdigit():
                                # Ignoring small or empty fields or numerical values
                                text = nlp(element[source])
                                chunks = []
                                if len(text) > MAX_LENGTH:  # We have to many tokens
                                    for i in range(0, len(text), MAX_LENGTH):
                                        chunks.append(text[i: i + MAX_LENGTH])
                                else:
                                    chunks.append(text)
                                if len(text) > 0:
                                    for chunk in chunks:
                                        doc_embedding = sentence_model.encode(chunk.text, convert_to_tensor=False)
                                        for j, concept in enumerate(nlp_concepts):
                                            score = hybrid_similarity(chunk, concept, doc_embedding, trf_concepts[j],
                                                                      exact_weight=EXACT_WEIGHT,
                                                                      semantic_weight=1 - EXACT_WEIGHT)
                                            if score > 0.6:  # Arbitrary hreshold for creating a link
                                                # Edges contain provenance information for safekeeping
                                                edge = {
                                                    "_from": document['_id'],
                                                    "_to": concepts[j]['_id'],
                                                    "question": question,
                                                    "source": source,
                                                    "score": str(score),
                                                    "type": "hybrid_similarity",
                                                    "exact_weight": str(EXACT_WEIGHT),
                                                    "semantic_weight": str(1 - EXACT_WEIGHT)
                                                }
                                                print(f"{text.text} <=> {concept.text} = {score}")
                                                print(concepts[j]["name"])
                                                edge_collection.insert(edge)


def cleanup_term_list(concepts : list, nlp_doc_list: list[Doc]) -> tuple[list, list[Doc]]:
    """
    Removes unwanted terms from a list of thesaurus concepts.
    Namely : Single digits, Concepts containing only an Auxilliary term or determinant.
    :param concepts: A list containing ArangoDB documents
    :param nlp_doc_list: A list containing tokenized spacy documents
    :return: The same list but cleaned up
    """
    index = 0
    while index < len(nlp_doc_list):
        doc = nlp_doc_list[index]
        if len(doc) == 0: # Document is empty
            nlp_doc_list.pop(index)
            concepts.pop(index)
        elif len(doc) == 1:  # Document contains a single token
            # We check if the token is irrelevant when alone : tags from https://universaldependencies.org/u/pos/
            if doc[0].pos_ in ["AUX", "DET", "PRON", "SYM", "CCONJ", "ADP", "PUNCT", "NUM"] or len(doc.text) < 3 or doc.text.replace('.', '').isdigit():
                print(f"{doc[0]} is a {doc[0].pos_}")
                nlp_doc_list.pop(index)
                concepts.pop(index)
            else:
                index += 1
        else:
            index += 1

    return concepts, nlp_doc_list


def link_all_notices() -> None:
    """
    Links all notice collections to thesaurus collections in the database.
    """
    load_dotenv()
    client = ArangoClient(hosts=getenv("DB_ADDRESS"))
    db = client.db(
        getenv("DB_NAME"),
        username=getenv("DB_USER"),
        password=getenv("DB_PASSWORD")
    )

    notice_collections = getenv("DOC_COLLECTIONS").split(",")

    for coll in notice_collections:
        edge_coll = f"{coll}_linking"
        if db.has_collection(edge_coll):
            db.collection(edge_coll).truncate()

    thesaurus_collections = getenv("THESO_COLLECTIONS").split(",")

    for document_collection in notice_collections:
        for theso_collection in thesaurus_collections:
            print(theso_collection)
            link_kg_node_with_thesaurus(db, theso_collection, document_collection)
