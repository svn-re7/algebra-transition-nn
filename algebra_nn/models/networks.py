import torch
from torch import nn

from algebra_nn.encoding import VOCAB_SIZE


class Perceptron(nn.Module):
    def __init__(self, input_size: int, hidden_size: int):
        super().__init__()
        self.layers = nn.Sequential(
            nn.Linear(input_size, hidden_size),
            nn.Tanh(),
            nn.Linear(hidden_size, 1),
        )

    def forward(self, inputs: torch.Tensor) -> torch.Tensor:
        return self.layers(inputs).squeeze(1)


class CharacterGRU(nn.Module):
    def __init__(self, hidden_size: int, embedding_size: int):
        super().__init__()
        self.embedding = nn.Embedding(VOCAB_SIZE, embedding_size, padding_idx=0)
        self.recurrent = nn.GRU(embedding_size, hidden_size, batch_first=True)
        self.head = nn.Linear(2 * hidden_size, 1)

    def forward(self, tokens: torch.Tensor) -> torch.Tensor:
        lengths = tokens.ne(0).sum(dim=1).clamp_min(1)
        tokens = tokens[:, :int(lengths.max())]
        mask = tokens.ne(0)
        states, _ = self.recurrent(self.embedding(tokens))
        # выходы на заполнителях исключаются из обоих способов агрегации.
        last = states[torch.arange(tokens.size(0), device=tokens.device), lengths - 1]
        mean = (states * mask.unsqueeze(2)).sum(dim=1) / lengths.unsqueeze(1)
        return self.head(torch.cat((last, mean), dim=1)).squeeze(1)


def build_network(variant: str, input_size: int, hidden_size: int, embedding_size: int) -> nn.Module:
    if variant == "gru":
        return CharacterGRU(hidden_size, embedding_size)
    if variant in {"mlp_raw", "mlp_structured"}:
        return Perceptron(input_size, hidden_size)
    raise ValueError(f"Unknown model: {variant}")
