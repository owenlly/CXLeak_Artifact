"""Original CNN+BiGRU training settings; invoked by the experiment's train.py."""
import importlib.metadata
import os
import random

from model import CLASSES, SEQUENCE_LENGTH, load_split, write_json


def train(directory, output, *, epochs=150, threads=16):
    os.environ['CUDA_VISIBLE_DEVICES'] = '-1'
    os.environ['TF_CPP_MIN_LOG_LEVEL'] = '3'
    os.environ['TF_NUM_INTRAOP_THREADS'] = str(threads)
    os.environ['TF_NUM_INTEROP_THREADS'] = '2'
    import numpy as np
    import tensorflow as tf
    from tensorflow.keras.callbacks import EarlyStopping, ModelCheckpoint, ReduceLROnPlateau
    from tensorflow.keras.optimizers import Adam
    from .network import create_cnn_model_BN_BiGRU

    random.seed(42)
    np.random.seed(42)
    tf.random.set_seed(42)
    x_train, y_train, _ = load_split(directory, 'train', 'cnn-bigru')
    x_val, y_val, _ = load_split(directory, 'val', 'cnn-bigru')
    checkpoint = output / 'model.keras'
    write_json(output / 'training.json', {
        'model': 'CNN+BiGRU', 'seed': 42,
        'training_samples': len(x_train), 'validation_samples': len(x_val),
        'parameters': {'batch_size': 16, 'max_epochs': epochs,
                       'optimizer': 'Adam', 'learning_rate': 0.001,
                       'loss': 'categorical_crossentropy'},
        'callbacks': {
            'early_stopping': {'monitor': 'val_loss', 'patience': 10,
                               'restore_best_weights': True},
            'reduce_lr': {'monitor': 'val_loss', 'factor': 0.5, 'patience': 5,
                          'min_lr': 1e-7},
            'checkpoint': {'monitor': 'val_accuracy', 'save_best_only': True}},
        'versions': {'tensorflow': tf.__version__, 'numpy': np.__version__,
                     'keras': importlib.metadata.version('keras')}})

    model = create_cnn_model_BN_BiGRU((SEQUENCE_LENGTH, 1), CLASSES)
    model.compile(optimizer=Adam(learning_rate=0.001),
                  loss='categorical_crossentropy',
                  metrics=['accuracy', 'top_k_categorical_accuracy'])
    callbacks = [
        EarlyStopping(monitor='val_loss', patience=10, restore_best_weights=True, verbose=1),
        ReduceLROnPlateau(monitor='val_loss', factor=0.5, patience=5, min_lr=1e-7, verbose=1),
        ModelCheckpoint(checkpoint, monitor='val_accuracy', save_best_only=True, verbose=1),
    ]
    history = model.fit(x_train, y_train, batch_size=16, epochs=epochs,
                        validation_data=(x_val, y_val), callbacks=callbacks, verbose=2)
    write_json(output / 'history.json', {
        key: [float(value) for value in values] for key, values in history.history.items()})
    # Keep the checkpoint selected by validation accuracy, as in the original script.
    # Do not overwrite it with the weights restored by EarlyStopping on validation loss.
    if not checkpoint.is_file():
        raise RuntimeError('Training did not produce a validation-accuracy checkpoint')
    return checkpoint
