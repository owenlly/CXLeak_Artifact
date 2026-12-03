"""CNN+BiGRU architecture from the original Table V training script."""
from tensorflow.keras.models import Sequential
from tensorflow.keras.layers import (
    Activation, BatchNormalization, Bidirectional, Conv1D, Dense, Dropout,
    GRU, Input, MaxPooling1D,
)


def create_cnn_model_BN_BiGRU(input_shape, num_classes):
    """
    CNN model with BatchNormalization after each convolution block
    """
    model = Sequential([
        Input(shape=input_shape),

        # First CNN block
        Conv1D(filters=64, kernel_size=3, padding='same'),
        BatchNormalization(),
        Activation('relu'),
        Conv1D(filters=64, kernel_size=3, padding='same'),
        BatchNormalization(),
        Activation('relu'),
        MaxPooling1D(pool_size=2),
        Dropout(0.25),

        # Second CNN block
        Conv1D(filters=128, kernel_size=3, padding='same'),
        BatchNormalization(),
        Activation('relu'),
        Conv1D(filters=128, kernel_size=3, padding='same'),
        BatchNormalization(),
        Activation('relu'),
        MaxPooling1D(pool_size=2),
        Dropout(0.25),

        # Third CNN block
        Conv1D(filters=256, kernel_size=3, padding='same'),
        BatchNormalization(),
        Activation('relu'),
        MaxPooling1D(pool_size=2),
        Dropout(0.3),

        # Replace Flatten with BiGRU
        Bidirectional(GRU(128, return_sequences=False, dropout=0.2)),

        # Dense layers
        Dense(512),
        BatchNormalization(),
        Activation('relu'),
        Dropout(0.5),

        Dense(256),
        BatchNormalization(),
        Activation('relu'),
        Dropout(0.5),

        Dense(num_classes, activation='softmax')
    ])
    
    return model
