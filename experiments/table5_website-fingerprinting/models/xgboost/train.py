"""Original XGBoost training settings; invoked by the experiment's train.py."""
from model import load_split, write_json


def train(directory, output, *, threads=16):
    import numpy as np
    import sklearn
    import xgboost as xgb

    x_train, y_train, _ = load_split(directory, 'train', 'xgboost')
    parameters = {'n_estimators': 100, 'learning_rate': 0.05, 'max_depth': 7,
                  'random_state': 42, 'n_jobs': threads}
    write_json(output / 'training.json', {
        'model': 'XGBoost', 'training_samples': len(x_train),
        'parameters': parameters, 'serialization': 'XGBoost native Booster UBJSON',
        'versions': {'xgboost': xgb.__version__, 'numpy': np.__version__,
                     'scikit-learn': sklearn.__version__}})
    model = xgb.XGBClassifier(**parameters)
    model.fit(x_train, y_train)
    checkpoint = output / 'model.ubj'
    model.get_booster().save_model(checkpoint)
    return checkpoint
